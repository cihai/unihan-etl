"""Compare this checkout with a published UNIHAN release.

Reads the UNIHAN report (UAX #38, "TR38") and ``Unihan.zip`` from unicode.org.
Downloads land in ``$XDG_CACHE_HOME/unihan-etl-releases``, outside the
repository. Nothing here writes to the checkout.
"""

from __future__ import annotations

import argparse
import collections
import concurrent.futures
import dataclasses
import html.parser
import itertools
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import typing as t
import urllib.parse
import urllib.request
import zipfile

from unihan_etl import constants, expansion

if t.TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

REPO = pathlib.Path(__file__).resolve().parents[3]
QUICK = REPO / "src" / "unihan_etl" / "data_files" / "quick"
CACHE = (
    pathlib.Path(os.environ.get("XDG_CACHE_HOME") or pathlib.Path.home() / ".cache")
    / "unihan-etl-releases"
)
TR38 = "https://www.unicode.org/reports/tr38/"
PUBLIC = "https://www.unicode.org/Public/"
SHARDS = 4
MANIFEST_FILE = {
    field: name
    for name, fields in constants.UNIHAN_MANIFEST.items()
    for field in fields
}


class DriverError(Exception):
    """A request the driver cannot satisfy, reported as one line."""


@dataclasses.dataclass
class Cell:
    """Text and links of one table cell or list item."""

    text: str = ""
    links: list[tuple[str, str]] = dataclasses.field(default_factory=list)


class Tr38Parser(html.parser.HTMLParser):
    """Collect TR38's tables and its Modifications list.

    Text under ``class="removed"`` is skipped: proposed updates keep deleted
    wording in the page beside its replacement.
    """

    def __init__(self) -> None:
        super().__init__()
        self.tables: list[tuple[str, list[list[Cell]]]] = []
        self.notes: list[tuple[str, list[Cell]]] = []
        self._cell: Cell | None = None
        self._href: str | None = None
        self._href_start = 0
        self._removed: tuple[str, int] | None = None
        self._in_notes = False
        self._heading: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Open a table, row, cell, link or list item."""
        attr = {name: value or "" for name, value in attrs}
        if self._removed:
            name, depth = self._removed
            self._removed = (name, depth + (tag == name))
            return
        if "removed" in attr.get("class", "").split():
            self._removed = (tag, 1)
            return
        if tag == "table":
            self.tables.append((attr.get("summary", ""), []))
        elif tag == "tr" and self.tables:
            self.tables[-1][1].append([])
        elif tag in {"td", "th"} and self.tables and self.tables[-1][1]:
            self._cell = Cell()
            self.tables[-1][1][-1].append(self._cell)
        elif tag == "a":
            self._in_notes |= attr.get("name") == "Modifications"
            self._href = attr.get("href")
            self._href_start = len(self._cell.text) if self._cell else 0
        elif tag == "h3" and self._in_notes:
            self._heading = ""
        elif tag == "li" and self.notes:
            self._cell = Cell()
            self.notes[-1][1].append(self._cell)
        elif tag == "br" and self._cell:
            self._cell.text += "\n"
        elif tag in {"tt", "code"} and self._cell:
            self._cell.text += "`"

    def handle_endtag(self, tag: str) -> None:
        """Close whatever `handle_starttag` opened."""
        if self._removed:
            name, depth = self._removed
            depth -= tag == name
            self._removed = (name, depth) if depth else None
            return
        if tag == "a" and self._href and self._cell:
            text = self._cell.text[self._href_start :]
            self._cell.links.append((text.strip(), self._href))
            self._href = None
        elif tag in {"tt", "code"} and self._cell:
            self._cell.text += "`"
        elif tag in {"td", "th", "li"}:
            self._cell = None
        elif tag == "h3" and self._heading is not None:
            self.notes.append((self._heading.strip(), []))
            self._heading = None

    def handle_data(self, data: str) -> None:
        """Append text to the open heading or cell."""
        if self._removed:
            return
        text = re.sub(r"\s+", " ", data)
        if self._heading is not None:
            self._heading += text
        elif self._cell:
            self._cell.text += text


@dataclasses.dataclass(frozen=True)
class Property:
    """What TR38 says about one field.

    Attributes
    ----------
    file : str
        Member of ``Unihan.zip`` that carries the field.
    delimiter : str
        ``space`` for a multi-value field, ``N/A`` for a single value.
    syntax : str
        Regular expression, one alternative per line.
    """

    file: str
    delimiter: str
    syntax: str


@dataclasses.dataclass(frozen=True)
class Report:
    """One TR38 revision.

    Attributes
    ----------
    version : str
        Unicode version, such as ``18.0.0``.
    revision : int
        TR38 revision. Proposed updates take the even numbers.
    draft : bool
        Whether this revision is a proposed update.
    date : str
        Publication date.
    previous : str | None
        URL of the published revision before this one.
    properties : dict[str, Property]
        Fields the revision documents.
    removals : dict[str, str]
        Removed field to the committee decision that removed it.
    notes : list[Cell]
        This revision's Modifications entries.
    """

    version: str
    revision: int
    draft: bool
    date: str
    previous: str | None
    properties: dict[str, Property]
    removals: dict[str, str]
    notes: list[Cell]

    @property
    def url(self) -> str:
        """Pinned URL, which keeps resolving to this revision."""
        return f"{TR38}tr38-{self.revision}.html"


def fetch(url: str) -> bytes:
    """Return the body of a unicode.org URL."""
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "unihan-etl update-unihan"},
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        body: bytes = response.read()
    return body


def store(path: pathlib.Path, body: bytes) -> None:
    """Write a download so that parallel runs never read half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as partial:
        partial.write(body)
    pathlib.Path(partial.name).replace(path)


def parse_report(page: str) -> Report:
    """Parse one TR38 page."""
    parser = Tr38Parser()
    parser.feed(page)

    header: dict[str, Cell] = {}
    files: dict[str, str] = {}
    removals: dict[str, str] = {}
    raw: dict[str, dict[str, str]] = {}
    for summary, rows in parser.tables:
        pairs = {r[0].text.strip(): r[1] for r in rows if len(r) == 2}
        if "This Version" in pairs:
            header = pairs
        elif re.fullmatch(r"k[A-Z]\w+", summary):
            raw[summary] = {
                name: re.sub(r"\s*\n\s*", "\n", cell.text).strip()
                for name, cell in pairs.items()
            }
        elif summary == "Unihan database properties":
            for name, cell in pairs.items():
                files.update(dict.fromkeys(re.findall(r"k[A-Z]\w+", cell.text), name))
        elif summary == "Properties added or dropped":
            for row in rows:
                removals.update(
                    (text, href)
                    for text, href in (row[2].links if len(row) == 3 else [])
                )

    version = re.search(r"\d+\.\d+\.\d+", header["Version"].text if header else "")
    if version is None or not raw or not parser.notes:
        msg = "TR38 changed its page layout; update Tr38Parser"
        raise DriverError(msg)
    previous = header["Previous Version"].links
    return Report(
        version=version[0],
        revision=int(header["Revision"].text),
        draft=int(header["Revision"].text) % 2 == 0,
        date=header["Date"].text.strip(),
        previous=previous[0][1] if previous else None,
        properties={
            name: Property(
                file=files.get(name, "?"),
                delimiter=rows.get("Delimiter", "?"),
                syntax=rows.get("Syntax", "?"),
            )
            for name, rows in raw.items()
        },
        removals=removals,
        notes=parser.notes[0][1],
    )


def load_report(url: str) -> Report:
    """Return a TR38 revision, caching published ones only.

    The bare URL and drafts change in place, so they are read every time.
    """
    name = url.rsplit("/", 1)[-1]
    cached = CACHE / name if re.fullmatch(r"tr38-\d*[13579]\.html", name) else None
    if cached and cached.is_file():
        return parse_report(cached.read_text(encoding="utf-8"))
    body = fetch(url)
    report = parse_report(body.decode("utf-8", errors="replace"))
    if cached:
        store(cached, body)
    return report


def published() -> Iterator[Report]:
    """Yield published revisions, newest first."""
    url: str | None = TR38
    while url:
        report = load_report(url)
        yield report
        url = report.previous


def find_report(version: str) -> Report:
    """Return the revision for ``latest``, ``draft`` or a Unicode version."""
    if version == "latest":
        return next(published())
    if version == "draft":
        report = load_report(f"{TR38}proposed.html")
        if not report.draft:
            msg = "no proposed update is open"
            raise DriverError(msg)
        return report
    wanted = tuple(int(part) for part in version.split("."))
    for report in published():
        have = tuple(int(part) for part in report.version.split("."))
        if have == wanted:
            return report
        if have < wanted:
            break
    msg = f"no published TR38 revision for Unicode {version}; see `releases`"
    raise DriverError(msg)


def load_zip(version: str) -> pathlib.Path:
    """Return the path of a release's own ``Unihan.zip``."""
    path = CACHE / version / "Unihan.zip"
    if not path.is_file():
        store(path, fetch(f"{PUBLIC}{version}/ucd/Unihan.zip"))
    return path


def read_rows(archive: pathlib.Path, member: str) -> Iterator[tuple[str, str, str]]:
    """Yield ``(ucn, field, value)`` from one member without extracting it."""
    with zipfile.ZipFile(archive) as zf, zf.open(member) as lines:
        for line in lines:
            if line.startswith(b"U+"):
                ucn, field, value = line.decode("utf-8").rstrip("\r\n").split("\t")
                yield ucn, field, value


@dataclasses.dataclass
class Scan:
    """What one file of a release does to this checkout's expansion code."""

    member: str
    counts: collections.Counter[str] = dataclasses.field(
        default_factory=collections.Counter,
    )
    expand_errors: dict[str, str] = dataclasses.field(default_factory=dict)
    json_errors: dict[str, str] = dataclasses.field(default_factory=dict)
    sampled: dict[tuple[str, str], str] = dataclasses.field(default_factory=dict)


def scan_shard(
    archive: pathlib.Path,
    member: str,
    samples: frozenset[tuple[str, str]],
    shard: int,
) -> Scan:
    """Expand and JSON-encode every ``SHARDS``-th value in one file."""
    scan = Scan(member)
    rows = itertools.islice(read_rows(archive, member), shard, None, SHARDS)
    for ucn, field, value in rows:
        scan.counts[field] += 1
        if (ucn, field) in samples:
            scan.sampled[ucn, field] = value
        if field not in MANIFEST_FILE:
            continue
        try:
            expanded = expansion.expand_field(field, value)
        except Exception as e:  # noqa: BLE001
            scan.expand_errors.setdefault(
                field,
                f"{ucn} {value!r} raises {type(e).__name__}",
            )
            continue
        try:
            json.dumps(expanded)
        except TypeError as e:
            scan.json_errors.setdefault(field, f"{ucn} {value!r}: {e}")
    return scan


def quick_rows() -> tuple[dict[str, set[str]], dict[tuple[str, str], str]]:
    """Return the quick fixture's header fields per file, and its rows."""
    headers: dict[str, set[str]] = {}
    rows: dict[tuple[str, str], str] = {}
    for path in sorted(QUICK.glob("Unihan_*.txt")):
        text = path.read_text(encoding="utf-8")
        headers[path.name] = set(re.findall(r"^#\t(k\w+)", text, re.MULTILINE))
        for line in text.splitlines():
            if line.startswith("U+"):
                ucn, field, value = line.split("\t")
                rows[ucn, field] = value
    return headers, rows


def names(fields: t.Iterable[str]) -> str:
    """Join field names for one line of output."""
    return ", ".join(sorted(fields))


def find_problems(report: Report, scans: Sequence[Scan]) -> Iterator[str]:
    """Yield one line per way the checkout disagrees with a release."""
    data_file = {field: scan.member for scan in scans for field in scan.counts}
    manifest = set(MANIFEST_FILE)

    if new := data_file.keys() - manifest:
        yield f"in the release, not in UNIHAN_MANIFEST: {names(new)}"
    if gone := manifest - data_file.keys():
        yield f"in UNIHAN_MANIFEST, not in the release: {names(gone)}"
    for field in sorted(manifest & data_file.keys()):
        if MANIFEST_FILE[field] != data_file[field]:
            yield (
                f"{field}: UNIHAN_MANIFEST says {MANIFEST_FILE[field]}, "
                f"release has it in {data_file[field]}; exported alone it is empty"
            )
    for scan in scans:
        for field, detail in scan.expand_errors.items():
            yield f"{field}: expansion fails, {detail}"
        for field, detail in scan.json_errors.items():
            yield f"{field}: JSON export fails, {detail}"

    listed = {*constants.SPACE_DELIMITED_FIELDS, *constants.CUSTOM_DELIMITED_FIELDS}
    if unknown := listed - manifest:
        yield f"in a delimiter list, not in UNIHAN_MANIFEST: {names(unknown)}"
    unsplit = {
        field
        for field, prop in report.properties.items()
        if field in manifest
        and prop.delimiter == "space"
        and field not in constants.SPACE_DELIMITED_FIELDS
        and not hasattr(expansion, f"expand_{field}")
    }
    if unsplit:
        yield f"space-delimited upstream, never split here: {names(unsplit)}"

    package = json.loads((REPO / "datapackage.json").read_text(encoding="utf-8"))
    described = {
        field["name"]
        for resource in package["resources"]
        for field in resource["schema"]["fields"]
    } - set(constants.INDEX_FIELDS)
    if missing := manifest - described:
        yield f"missing from datapackage.json: {names(missing)}"
    if extra := described - manifest:
        yield f"only in datapackage.json: {names(extra)}"

    headers, rows = quick_rows()
    if leftover := {field for _, field in rows} - manifest:
        yield f"quick fixture still has rows for: {names(leftover)}"
    for name, fields in constants.UNIHAN_MANIFEST.items():
        if differs := headers.get(name, set()) ^ set(fields):
            yield f"quick/{name} header disagrees with the manifest: {names(differs)}"

    readme = (REPO / "README.md").read_text(encoding="utf-8")
    claimed = re.findall(r"UNIHAN Version (\d+\.\d+\.\d+)", readme)
    if claimed != [report.version]:
        yield f"README.md claims {', '.join(claimed) or 'no version'}"


def find_notes(report: Report, scans: Sequence[Scan]) -> Iterator[str]:
    """Yield one line per difference that needs judgement, not a fix."""
    data = {field for scan in scans for field in scan.counts}
    if differs := data ^ report.properties.keys():
        yield f"TR38 and Unihan.zip disagree on: {names(differs)}"
    single = {
        field
        for field, prop in report.properties.items()
        if prop.delimiter == "N/A" and field in constants.SPACE_DELIMITED_FIELDS
    }
    if single:
        yield f"single-value upstream, expanded to a list here: {names(single)}"
    _, rows = quick_rows()
    if absent := set(MANIFEST_FILE) - {field for _, field in rows}:
        yield f"no sample row in the quick fixture: {names(absent)}"
    real = {key: value for scan in scans for key, value in scan.sampled.items()}
    stale = collections.Counter(
        field for (ucn, field), value in rows.items() if real.get((ucn, field)) != value
    )
    if stale:
        counted = ", ".join(f"{field} ({n})" for field, n in sorted(stale.items()))
        yield f"quick fixture rows that differ from the release: {counted}"


def scan_release(version: str) -> list[Scan]:
    """Scan every file of a release in parallel."""
    archive = load_zip(version)
    with zipfile.ZipFile(archive) as zf:
        members = sorted(
            n for n in zf.namelist() if re.fullmatch(r"Unihan_\w+\.txt", n)
        )
    samples = frozenset(quick_rows()[1])
    merged = {member: Scan(member) for member in members}
    with concurrent.futures.ProcessPoolExecutor(max_workers=8) as pool:
        futures = [
            pool.submit(scan_shard, archive, member, samples, shard)
            for member in members
            for shard in range(SHARDS)
        ]
        for part in (future.result() for future in futures):
            whole = merged[part.member]
            whole.counts += part.counts
            whole.expand_errors = part.expand_errors | whole.expand_errors
            whole.json_errors = part.json_errors | whole.json_errors
            whole.sampled |= part.sampled
    return list(merged.values())


def command_releases(args: argparse.Namespace) -> int:
    """List recent revisions and the one this checkout models."""
    manifest = set(MANIFEST_FILE)
    reports = list(itertools.islice(published(), args.limit))
    try:
        reports.insert(0, find_report("draft"))
    except DriverError as e:
        print(e)
    for report in reports:
        apart = len(manifest ^ report.properties.keys())
        print(
            f"{report.version:<8} revision {report.revision}  {report.date}  "
            f"{'draft' if report.draft else 'published':<9}  "
            f"{f'{apart} field names differ' if apart else 'field names match'}",
        )
    return 0


def command_notes(args: argparse.Namespace) -> int:
    """Print a release's change notes as Markdown with pinned links."""
    report = find_report(args.version)
    print(f"Unicode {report.version}, revision {report.revision}: {report.url}\n")
    for note in report.notes:
        text = re.sub(r"\s+", " ", note.text).strip()
        for label, href in dict(note.links).items():
            target = urllib.parse.urljoin(report.url, href)
            text = text.replace(label, f"[{label}]({target})", 1)
        print(f"- {text}")
    return 0


def command_diff(args: argparse.Namespace) -> int:
    """Print what changed between two releases, field by field."""
    old, new = find_report(args.old), find_report(args.new)
    before, after = old.properties, new.properties
    print(
        f"{old.version} (revision {old.revision}) -> "
        f"{new.version} (revision {new.revision})",
    )
    for field in sorted(after.keys() - before.keys()):
        prop = after[field]
        print(
            f"added      {field}: {prop.file}, delimiter {prop.delimiter}, "
            f"{new.url}#{field}",
        )
    for field in sorted(before.keys() - after.keys()):
        print(f"removed    {field}: {new.removals.get(field, 'no decision linked')}")
    for field in sorted(before.keys() & after.keys()):
        a, b = before[field], after[field]
        if "?" not in {a.file, b.file} and a.file != b.file:
            print(f"moved      {field}: {a.file} -> {b.file}")
        if a.delimiter != b.delimiter:
            print(f"delimiter  {field}: {a.delimiter} -> {b.delimiter}")
        # Revision 39 respelled [0-9] as \d throughout without changing meaning.
        left, right = (p.syntax.replace("[0-9]", r"\d").split("\n") for p in (a, b))
        if left != right:
            print(f"syntax     {field}: {new.url}#{field}")
            for sign, lines, other in (("-", left, right), ("+", right, left)):
                for line in lines:
                    if line not in other:
                        print(f"             {sign} {line}")
    return 0


def shape(value: str) -> str:
    """Reduce a value to its form, so rows can be grouped by it."""

    def kind(char: str) -> str:
        if char.isdigit():
            return "9"
        return "a" if char.isalpha() else char

    # Repeated punctuation is meaningful: 212'.0 and 212'''.0 differ.
    return "".join(
        key if key in "9a" else "".join(run)
        for key, run in itertools.groupby(value, key=kind)
    )


def command_rows(args: argparse.Namespace) -> int:
    """Print one real row per distinct form of a field's value."""
    report = find_report(args.version)
    if args.field not in report.properties:
        msg = f"{args.field} is not a field in Unicode {report.version}"
        raise DriverError(msg)
    archive = load_zip(report.version)
    seen: dict[str, tuple[str, str]] = {}
    counts: collections.Counter[str] = collections.Counter()
    for ucn, field, value in read_rows(archive, report.properties[args.field].file):
        if field == args.field:
            form = shape(value)
            counts[form] += 1
            seen.setdefault(form, (ucn, value))
    for form, _ in counts.most_common(args.limit):
        ucn, value = seen[form]
        print(f"{ucn}\t{args.field}\t{value}")
    print(
        f"{counts.total()} rows, {len(counts)} forms, "
        f"{min(args.limit, len(counts))} shown",
        file=sys.stderr,
    )
    return 0


def command_check(args: argparse.Namespace) -> int:
    """Report every way this checkout disagrees with a release."""
    report = find_report(args.version)
    print(f"checking against Unicode {report.version}, {report.url}")
    scans = scan_release(report.version)
    problems = list(find_problems(report, scans))
    for problem in problems:
        print(f"FAIL  {problem}")
    for note in find_notes(report, scans):
        print(f"note  {note}")
    values = sum(scan.counts.total() for scan in scans)
    print(f"{len(problems)} problems, {values} values expanded")
    return bool(problems)


def run_cli(*argv: str | pathlib.Path) -> subprocess.CompletedProcess[str]:
    """Run this checkout's ``unihan-etl`` command."""
    return subprocess.run(
        [sys.executable, "-m", "unihan_etl", *map(str, argv)],
        capture_output=True,
        text=True,
        check=False,
    )


def command_export(args: argparse.Namespace) -> int:
    """Export through the real CLI and compare row counts with the release.

    Each named field is exported alone. With no field, everything is exported
    in one run.
    """
    report = find_report(args.version)
    archive = load_zip(report.version)
    expected: dict[str, set[str]] = collections.defaultdict(set)
    with zipfile.ZipFile(archive) as zf:
        members = zf.namelist()
    for member in members:
        for ucn, field, _ in read_rows(archive, member):
            expected[field].add(ucn)

    with tempfile.TemporaryDirectory(prefix="unihan-export-") as tmp:
        work = pathlib.Path(tmp)
        store = ("-z", work / "Unihan.zip", "-w", work / "files")
        loaded = run_cli("download", "-s", archive, *store)
        if loaded.returncode:
            raise DriverError(loaded.stderr.strip())

        def export(field: str | None) -> bool:
            out = work / f"{field or 'all'}.json"
            only = ("-f", field) if field else ()
            ran = run_cli("export", *store, "-d", out, "-F", "json", *only)
            wanted = (
                expected.get(field, set())
                if field
                else set().union(*(expected.get(f, set()) for f in MANIFEST_FILE))
            )
            if ran.returncode:
                ok = False
                reason = ran.stderr.strip().splitlines()[-1:]
                verdict = f"exit {ran.returncode}, {' '.join(reason)}"
            else:
                count = len(json.loads(out.read_text(encoding="utf-8")))
                ok = 0 < count == len(wanted)
                verdict = f"{count} rows, release has {len(wanted)}"
            print(f"{'ok  ' if ok else 'FAIL'}  {field or 'all fields'}: {verdict}")
            return ok

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            passed = list(pool.map(export, args.fields or [None]))
    return not all(passed)


def run_tests(root: pathlib.Path, archive: pathlib.Path) -> tuple[int, list[str]]:
    """Run the suite against the package in ``root``; return its failures.

    MIGRATION's doctests download into the user's cache directory while
    ``test_has_valid_zip`` reads it, so each copy gets a filled cache of its own.
    """
    home = root.with_name(f"{root.name}-xdg")
    seeded = home / "unihan_etl" / "downloads" / "Unihan.zip"
    seeded.parent.mkdir(parents=True)
    shutil.copyfile(archive, seeded)
    ran = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-n", "4", "--reruns", "0", "-rfE"],
        cwd=root,
        env={
            **os.environ,
            "PYTHONPATH": str(root / "src"),
            "XDG_CACHE_HOME": str(home),
            "XDG_DATA_HOME": str(home),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    output = ran.stdout.strip().splitlines()
    lines = [line for line in output if line.startswith(("FAILED ", "ERROR "))]
    return ran.returncode, lines or output[-1:]


def drop_field(root: pathlib.Path, field: str) -> None:
    """Remove ``field`` from every list of fields in the copy at ``root``.

    Some tests only check that these lists agree with each other. They still
    pass here, so a failure comes from a test of the field itself.
    """
    source = root / "src" / "unihan_etl" / "constants.py"
    text, dropped = re.subn(
        rf'"{re.escape(field)}",',
        "",
        source.read_text(encoding="utf-8"),
    )
    if not dropped:
        msg = f"{field} is not in constants.py"
        raise DriverError(msg)
    source.write_text(text, encoding="utf-8")

    listed = re.compile(rf"(#|U\+[0-9A-F]+)\t{re.escape(field)}\s")
    for quick in (root / QUICK.relative_to(REPO)).glob("*.txt"):
        lines = quick.read_text(encoding="utf-8").splitlines(keepends=True)
        kept = "".join(line for line in lines if not listed.match(line))
        quick.write_text(kept, encoding="utf-8")

    descriptor = root / "datapackage.json"
    package = json.loads(descriptor.read_text(encoding="utf-8"))
    schema = package["resources"][0]["schema"]
    schema["fields"] = [f for f in schema["fields"] if f["name"] != field]
    descriptor.write_text(json.dumps(package), encoding="utf-8")


def command_bite(args: argparse.Namespace) -> int:
    """Remove a field in a copy and expect tests to fail."""
    listing = subprocess.run(
        ["git", "ls-files", "-z", "-co", "--exclude-standard"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    )
    tracked = [name for name in listing.stdout.split("\0") if name]
    archive = load_zip(find_report("latest").version)
    with tempfile.TemporaryDirectory(prefix="unihan-bite-") as tmp:
        roots = [pathlib.Path(tmp) / name for name in ("unchanged", "without")]
        for root, name in itertools.product(roots, tracked):
            if (REPO / name).is_file():
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((REPO / name).read_bytes())
        drop_field(roots[1], args.field)
        with concurrent.futures.ThreadPoolExecutor() as pool:
            (base, base_lines), (code, lines) = pool.map(
                run_tests,
                roots,
                [archive, archive],
            )
    if base:
        print("FAIL  the suite already fails with nothing removed:")
        print("\n".join(base_lines))
        return 1
    if any("ImportError" in line or "ModuleNotFoundError" in line for line in lines):
        print("FAIL  the copy did not import, so this proves nothing:")
        print("\n".join(lines))
        return 1
    if not code:
        print(f"FAIL  every test passes without {args.field}; nothing covers it")
        return 1
    print(f"ok    tests fail without {args.field}:")
    print("\n".join(lines))
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """Run one subcommand; exit 1 when the checkout fails it, 2 on bad input."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(required=True)

    def add(
        name: str, run: t.Callable[[argparse.Namespace], int]
    ) -> argparse.ArgumentParser:
        summary = (run.__doc__ or "").splitlines()[0]
        sub = commands.add_parser(name, help=summary, description=summary)
        sub.set_defaults(run=run)
        return sub

    release = "Unicode version, or `latest`"
    sub = add("releases", command_releases)
    sub.add_argument("--limit", type=int, default=4)
    sub = add("notes", command_notes)
    sub.add_argument("version", help=f"{release}, or `draft`")
    sub = add("diff", command_diff)
    sub.add_argument("old", help=release)
    sub.add_argument("new", help=f"{release}, or `draft`")
    sub = add("rows", command_rows)
    sub.add_argument("version", help=release)
    sub.add_argument("field")
    sub.add_argument("--limit", type=int, default=12)
    sub = add("check", command_check)
    sub.add_argument("version", nargs="?", default="latest", help=release)
    sub = add("export", command_export)
    sub.add_argument("version", help=release)
    sub.add_argument("fields", nargs="*")
    sub = add("bite", command_bite)
    sub.add_argument("field")

    args = parser.parse_args(argv)
    try:
        return int(args.run(args))
    except (DriverError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

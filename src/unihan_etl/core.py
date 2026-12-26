#!/usr/bin/env python
"""Download + ETL UNIHAN into structured format and export it."""

from __future__ import annotations

import argparse
import csv
import dataclasses
import enum
import fileinput
import functools
import json
import logging
import pathlib
import shutil
import sys
import typing as t
import zipfile
from urllib.request import urlretrieve

from unihan_etl import expansion
from unihan_etl.__about__ import (
    __description__,
    __title__,
    __version__,
)
from unihan_etl.constants import (
    ALLOWED_EXPORT_TYPES,
    DESTINATION_DIR,
    INDEX_FIELDS,
    UNIHAN_FIELDS,
    UNIHAN_FILES,
    UNIHAN_MANIFEST,
    UNIHAN_URL,
    UNIHAN_ZIP_PATH,
    WORK_DIR,
)
from unihan_etl.options import Options
from unihan_etl.util import _dl_progress, get_fields, ucn_to_unicode

if t.TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from typing import TypeGuard

    from unihan_etl.types import (
        ColumnData,
        ExpandedExport,
        ListifiedExport,
        LogLevel,
        ReportHookFn,
        StrPath,
        UntypedNormalizedData,
        UntypedUnihanData,
        UrlRetrieveFn,
    )


log = logging.getLogger(__name__)


def not_junk(line: str) -> bool:
    """Return False on newlines and C-style comments."""
    return line[0] != "#" and line != "\n"


def in_fields(
    c: str,
    fields: Sequence[str],
) -> bool:
    """Return True if string is in the default fields."""
    return c in tuple(fields) + INDEX_FIELDS


def filter_manifest(
    files: list[str],
) -> UntypedUnihanData:
    """Return filtered :attr:`~.UNIHAN_MANIFEST` from list of file names."""
    return {f: UNIHAN_MANIFEST[f] for f in files}


def files_exist(path: pathlib.Path, files: list[str]) -> bool:
    """Return True if all files exist in specified path."""
    return all((pathlib.Path(path) / f).exists() for f in files)


class FieldNotFound(Exception):
    """Raise if field not found in file list."""

    def __init__(self, field: str) -> None:
        super().__init__(f"Field not found in file list: '{field}'")


class FileNotSupported(Exception):
    """Raise if field requested is not included in current file list."""

    def __init__(self, field: str) -> None:
        super().__init__(f"File not supported: '{field}'")


#: Return list of files from list of fields.
def get_files(fields: Sequence[str]) -> list[str]:
    """Return list of files required by fields. Simple dependency resolver."""
    files = set()

    for field in fields:
        if field in UNIHAN_FIELDS:
            for file_, file_fields in UNIHAN_MANIFEST.items():
                if any(file_ for h in fields if h in file_fields):
                    files.add(file_)
        else:
            raise FieldNotFound(str(field))

    return list(files)


DEFAULT_OPTIONS = Options()


def get_parser() -> argparse.ArgumentParser:
    """
    Return :py:class:`argparse.ArgumentParser` instance for CLI.

    Returns
    -------
    :py:class:`argparse.ArgumentParser` :
        argument parser for CLI use.
    """
    parser = argparse.ArgumentParser(prog=__title__, description=__description__)
    parser.add_argument(
        "-v",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "-s",
        "--source",
        dest="source",
        help=f"URL or path of zipfile. Default: {UNIHAN_URL}",
    )
    parser.add_argument(
        "-z",
        "--zip-path",
        dest="zip_path",
        help=f"Path the zipfile is downloaded to. Default: {UNIHAN_ZIP_PATH}",
    )
    parser.add_argument(
        "-d",
        "--destination",
        dest="destination",
        help=f"Output of .csv. Default: {DESTINATION_DIR}/unihan.{{json,csv,yaml}}",
    )
    parser.add_argument(
        "-w",
        "--work-dir",
        dest="work_dir",
        help=f"Default: {WORK_DIR}",
    )
    parser.add_argument(
        "-F",
        "--format",
        dest="format",
        choices=ALLOWED_EXPORT_TYPES,
        help=f"Default: {DEFAULT_OPTIONS.format}",
    )
    parser.add_argument(
        "--no-expand",
        dest="expand",
        action="store_false",
        help=(
            "Don't expand values to lists in multi-value UNIHAN fields. "
            "Doesn't apply to CSVs."
        ),
    )
    parser.add_argument(
        "--no-prune",
        dest="prune_empty",
        action="store_false",
        help=("Don't prune fields with empty keys" + "Doesn't apply to CSVs."),
    )
    parser.add_argument(
        "--no-cache",
        dest="cache",
        action="store_false",
        help="Don't reuse the cached UNIHAN zip (force re-download and re-extract).",
    )
    parser.add_argument(
        "-f",
        "--fields",
        dest="fields",
        nargs="*",
        help=(
            "Fields to use in export. Separated by spaces. "
            f"All fields used by default. Fields: {', '.join(UNIHAN_FIELDS)}"
        ),
    )
    parser.add_argument(
        "-i",
        "--input-files",
        dest="input_files",
        nargs="*",
        help=(
            "Files inside zip to pull data from. Separated by spaces. "
            f"All files used by default. Files: {', '.join(UNIHAN_FILES)}"
        ),
    )
    parser.add_argument(
        "-l",
        "--log_level",
        dest="log_level",
        choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
    )
    return parser


@functools.lru_cache(maxsize=256)
def _zip_integrity_ok(zip_path: str, mtime_ns: int, size: int) -> bool:
    """Return True if the zip is structurally valid and every member's CRC passes.

    Memoized on the file's ``(path, mtime_ns, size)`` fingerprint so the
    expensive :meth:`zipfile.ZipFile.testzip` (which decompresses every member)
    runs once per file state -- repeat checks of an unchanged archive are free.
    The ``mtime_ns``/``size`` args are the cache key, not used directly.
    """
    if not zipfile.is_zipfile(zip_path):
        log.info("Not a valid zip: %s", zip_path)
        return False
    with zipfile.ZipFile(zip_path) as zf:
        bad_member = zf.testzip()
    if bad_member is not None:
        log.info("Zip member failed CRC check: %s", bad_member)
        return False
    log.info("Exists, is valid zip: %s", zip_path)
    return True


def has_valid_zip(zip_path: StrPath) -> bool:
    """Return True if a valid zip exists at ``zip_path``.

    The structural and member-CRC checks are memoized on the file's
    ``(path, mtime, size)`` fingerprint, so repeated calls on an unchanged
    archive only pay a ``stat`` rather than re-decompressing the whole zip.

    Parameters
    ----------
    zip_path : str or pathlib.Path
        absolute path to zip

    Returns
    -------
    bool :
        True if valid zip exists at path
    """
    if not isinstance(zip_path, pathlib.Path):
        zip_path = pathlib.Path(zip_path)

    if not zip_path.is_file():
        log.info("Exists, but is not a file: %s", zip_path)
        return False

    st = zip_path.stat()
    return _zip_integrity_ok(str(zip_path), st.st_mtime_ns, st.st_size)


def zip_has_files(files: list[str], zip_file: zipfile.ZipFile) -> bool:
    """Return True if zip has the files inside.

    Parameters
    ----------
    files : list of str
        files inside zip file
    zip_file : :py:class:`zipfile.ZipFile`

    Returns
    -------
    bool :
        True if files inside of `:py:meth:`zipfile.ZipFile.namelist()`
    """
    return bool(set(files).issubset(set(zip_file.namelist())))


def download(
    url: StrPath,
    dest: pathlib.Path,
    urlretrieve_fn: UrlRetrieveFn = urlretrieve,
    reporthook: ReportHookFn | None = None,
    cache: bool = True,
) -> pathlib.Path:
    """Download UNIHAN zip from URL to destination.

    Parameters
    ----------
    url : str or pathlib.Path
        URL to download from.
    dest : pathlib.Path
        file path where download is to be saved.
    urlretrieve_fn: UrlRetrieveFn
        function to download file
    reporthook : ReportHookFn, Optional
        Function to write progress bar to stdout buffer.

    Returns
    -------
    pathlib.Path :
        destination where file downloaded to.
    """
    if not isinstance(dest, pathlib.Path):
        dest = pathlib.Path(dest)

    data_dir = dest.parent
    if not data_dir.exists():
        data_dir.mkdir(parents=True, exist_ok=True)

    if not has_valid_zip(dest) or not cache:
        log.info("Downloading Unihan.zip...")
        log.info("%s to %s", url, dest)
        if pathlib.Path(url).is_file():
            shutil.copy(url, dest)
        else:
            urlretrieve_fn(str(url), dest, reporthook)

    return pathlib.Path(dest)


def load_data(
    files: Sequence[pathlib.Path | str],
) -> fileinput.FileInput[str]:
    """Read UTF-8 lines from the UNIHAN files in order.

    Parameters
    ----------
    files : list of str

    Returns
    -------
    fileinput.FileInput
        Iterator over lines from the supplied files.
    """
    log.info(f"Loading data: {', '.join([str(s) for s in files])}")
    raw_data = fileinput.FileInput(
        files=files,
        encoding="utf-8",
    )
    log.info("Done loading data.")

    return raw_data


def extract_zip(zip_path: pathlib.Path, dest_dir: pathlib.Path) -> zipfile.ZipFile:
    """Extract zip file. Return :class:`zipfile.ZipFile` instance.

    Parameters
    ----------
    zip_file : pathlib.Path
        filepath to extract.
    dest_dir : pathlib.Path
        directory to extract to.

    Returns
    -------
    :class:`zipfile.ZipFile` :
        The extracted zip.
    """
    z = zipfile.ZipFile(zip_path)
    log.info("extract_zip dest dir: %s", dest_dir)
    z.extractall(dest_dir)

    return z


def normalize(
    raw_data: fileinput.FileInput[t.Any],
    fields: Sequence[str],
) -> UntypedNormalizedData:
    """Return normalized data from a UNIHAN data files.

    Parameters
    ----------
    raw_data : str
        combined text files from UNIHAN
    fields : list of str
        list of columns to pull

    Returns
    -------
    list :
        list of unihan character information
    """
    log.info("Collecting field data...")
    items = {}
    for line in raw_data:
        if not_junk(line):
            line = line.strip().split("\t")
            if in_fields(line[1], fields):
                item = dict(zip(["ucn", "field", "value"], line, strict=False))
                char = ucn_to_unicode(item["ucn"])
                if char not in items:
                    items[char] = {}.fromkeys(fields)
                    items[char]["ucn"] = item["ucn"]
                    items[char]["char"] = char
                items[char][item["field"]] = str(item["value"])
        if log.isEnabledFor(logging.DEBUG):
            sys.stdout.write(f"\rProcessing line {id}")
            sys.stdout.flush()

    if log.isEnabledFor(logging.DEBUG):
        sys.stdout.write("\n")
        sys.stdout.flush()

    return list(items.values())


def expand_delimiters(normalized_data: UntypedNormalizedData) -> ExpandedExport:
    """Return expanded multi-value fields in UNIHAN.

    Parameters
    ----------
    normalized_data : list of dict
        Expects data in list of hashes, per :meth:`core.normalize`

    Returns
    -------
    list of dict :
        Items which have fields with delimiters and custom separation rules,
        will  be expanded. Including multi-value fields not using both fields
        (so all fields stay consistent).
    """
    for char in normalized_data:
        for field in char:
            assert isinstance(char, dict)
            if not char[field]:
                continue
            char[field] = expansion.expand_field(field, char[field])

    return normalized_data


def listify(
    data: UntypedNormalizedData,
    fields: Sequence[str],
) -> ListifiedExport:
    """Convert tabularized data to a CSV-friendly list.

    Parameters
    ----------
    data : list of dict
    params : list of str
        keys/columns, e.g. ['kDictionary']
    """
    list_data = [list(fields)]  # Add fields to first row
    list_data += [list(r.values()) for r in list(data)]
    return list_data


def export_csv(
    data: UntypedNormalizedData,
    destination: StrPath,
    fields: ColumnData,
) -> None:
    """Export UNIHAN in flattened, CSV format."""
    listified_data = listify(data, fields)

    with pathlib.Path(destination).open("w", encoding="utf-8") as f:
        csvwriter = csv.writer(f)
        csvwriter.writerows(listified_data)
        log.info("Saved output to: %s", destination)


def export_json(data: UntypedNormalizedData, destination: StrPath) -> None:
    """Export UNIHAN in JSON format."""
    with pathlib.Path(destination).open("w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        log.info("Saved output to: %s", destination)


def export_yaml(data: UntypedNormalizedData, destination: StrPath) -> None:
    """Export UNIHAN in YAML format."""
    import yaml

    class ExportDumper(yaml.SafeDumper):
        """Safe dumper that writes string enum members as their value."""

    ExportDumper.add_multi_representer(
        enum.StrEnum,
        lambda dumper, member: dumper.represent_str(member.value),
    )

    with pathlib.Path(destination).open("w", encoding="utf-8") as f:
        yaml.dump(
            data,
            stream=f,
            Dumper=ExportDumper,
            allow_unicode=True,
            default_flow_style=False,
        )
        log.info("Saved output to: %s", destination)


def is_default_option(field_name: str, val: t.Any) -> bool:
    """Return True if option is a unihan-etl default."""
    return bool(val == getattr(DEFAULT_OPTIONS, field_name, ""))


def validate_options(
    options: Options,
) -> TypeGuard[Options]:
    """Validate unihan-etl options."""
    if not is_default_option("input_files", options.input_files) and is_default_option(
        "fields",
        options.fields,
    ):
        # Filter fields when only files specified.
        try:
            options.fields = get_fields(filter_manifest(options.input_files))
        except (KeyError, FieldNotFound) as e:
            raise FileNotSupported(str(e)) from e
    elif not is_default_option("fields", options.fields) and is_default_option(
        "input_files",
        options.input_files,
    ):
        # Filter files when only field specified.
        options.input_files = get_files(options.fields)
    elif not is_default_option("fields", options.fields) and not is_default_option(
        "input_files",
        options.input_files,
    ):
        # Filter fields when only files specified.
        fields_in_files = get_fields(filter_manifest(options.input_files))

        not_in_field = [
            h for h in options.fields if h not in fields_in_files + list(INDEX_FIELDS)
        ]
        if not_in_field:
            raise FieldNotFound(", ".join(not_in_field))
    return True


class Packager:
    """Download, ETL, and customize an export of UNIHAN.

    UNIHAN Documentation: http://www.unicode.org/reports/tr38/
    """

    options: Options

    def __init__(
        self,
        options: Options | Mapping[str, t.Any] = DEFAULT_OPTIONS,
    ) -> None:
        """Initialize UNIHAN Packager.

        Parameters
        ----------
        options : dict or Options
            options values to override defaults.
        """
        if not isinstance(options, Options):
            options = Options(**options)

        validate_options(options)

        setup_logger(logger=None, level=options.log_level or DEFAULT_OPTIONS.log_level)

        merged_options = dataclasses.replace(
            DEFAULT_OPTIONS,
            **dataclasses.asdict(options),
        )

        self.options = merged_options

    def download(self, urlretrieve_fn: t.Any = urlretrieve) -> None:
        """Download raw UNIHAN data if not exists.

        Parameters
        ----------
        urlretrieve_fn : function
            function to download file
        """
        if not has_valid_zip(self.options.zip_path) or not self.options.cache:
            download(
                url=self.options.source,
                dest=self.options.zip_path,
                urlretrieve_fn=urlretrieve_fn,
                reporthook=_dl_progress,
                cache=self.options.cache,
            )

        if (
            not files_exist(self.options.work_dir, self.options.input_files)
            or not self.options.cache
        ):
            extract_zip(self.options.zip_path, self.options.work_dir)

    def export(self) -> UntypedNormalizedData | None:
        """Extract zip and process information into CSV's."""
        fields = list(self.options.fields)
        for k in INDEX_FIELDS:
            if k not in fields:
                fields.insert(0, k)

        files = [
            pathlib.Path(self.options.work_dir) / f for f in self.options.input_files
        ]

        # Replace {ext} with extension to use.
        self.options.destination = pathlib.Path(
            str(self.options.destination).format(ext=self.options.format),
        )

        if not self.options.destination.parent.exists():
            self.options.destination.parent.mkdir(parents=True, exist_ok=True)

        raw_data = load_data(files=files)
        data = normalize(raw_data, fields)

        # expand data hierarchically
        if self.options.expand and self.options.format != "csv":
            data = expand_delimiters(data)

            if self.options.prune_empty:
                for char in data:
                    if isinstance(char, dict):
                        for field in list(char.keys()):
                            if not char[field]:
                                char.pop(field, None)

        if self.options.format == "json":
            export_json(data, self.options.destination)
        elif self.options.format == "csv":
            export_csv(data, self.options.destination, fields)
        elif self.options.format == "yaml":
            export_yaml(data, self.options.destination)
        elif self.options.format == "python":
            return data
        else:
            log.info(f"Format {self.options.format} does not exist")
        return None

    @classmethod
    def from_cli(cls, argv: Sequence[str]) -> Packager:
        """Create Packager instance from CLI :mod:`argparse` arguments.

        Parameters
        ----------
        argv : list
            Arguments passed in via CLI.

        Returns
        -------
        :class:`~.Packager` :
            builder
        """
        parser = get_parser()

        args = parser.parse_args(argv)

        try:
            return cls(
                Options(**{k: v for k, v in vars(args).items() if v is not None}),
            )
        except Exception as e:
            sys.exit(str(e))


def setup_logger(
    logger: logging.Logger | None = None,
    level: LogLevel = "DEBUG",
) -> None:
    """Configure logger for CLI use.

    Parameters
    ----------
    logger : :py:class:`Logger`
        instance of logger
    level : str
        logging level, e.g. 'DEBUG'
    """
    if not logger:
        logger = logging.getLogger()
    if not logger.handlers:
        channel = logging.StreamHandler()

        logger.setLevel(level)
        logger.addHandler(channel)


if __name__ == "__main__":
    p = Packager.from_cli(sys.argv[1:])
    p.download()
    p.export()

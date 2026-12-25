---
name: update-unihan
description: Use when asked to verify, check or update UNIHAN / Unicode data in unihan-etl, bump it to a new Unicode version, add or remove a kField, see what a TR38 revision changed, or test an export against the real Unihan.zip.
---

# Update UNIHAN

unihan-etl models one UNIHAN release: its fields, the file each one is in, and
how each value splits. `unihan.py`, next to this file, compares that model with
what unicode.org publishes. It never writes to the checkout.

Needs `uv`, `git`, and network access to unicode.org. Paths and commands are
relative to the repository root.

## Find the release this checkout models

```console
$ uv run --frozen python .agents/skills/update-unihan/unihan.py releases
```

`field names match` marks the release the checkout models. A newer `published`
row is an update to make. A `draft` row is a preview of the next one.

## Verify the checkout

Check the release `releases` marked first (17.0.0 in these examples), then the
newest. A problem in both is an existing defect; a problem only in the newest is
part of the update.

```console
$ uv run --frozen python .agents/skills/update-unihan/unihan.py check 17.0.0
```

```console
$ uv run --frozen python .agents/skills/update-unihan/unihan.py check latest
```

`check` expands every value in the release. `FAIL` lines are defects and exit 1.
`note` lines need judgement and may be fine.

Then drive the real `unihan-etl` command. Each named field is exported alone,
which is how a field listed under the wrong file shows up as 0 rows:

```console
$ uv run --frozen python .agents/skills/update-unihan/unihan.py export latest kTotalStrokes kTayNumeric
```

With no field it exports everything to JSON in one run, in about a minute:

```console
$ uv run --frozen python .agents/skills/update-unihan/unihan.py export latest
```

## Read what a release changed

`notes` prints TR38's own change list with links to the committee decisions:

```console
$ uv run --frozen python .agents/skills/update-unihan/unihan.py notes latest
```

`diff` names each field the notes only count, and spells out syntax changes:

```console
$ uv run --frozen python .agents/skills/update-unihan/unihan.py diff 17.0.0 latest
```

Use `draft` as the version to preview the next release.

## Update to a new release

1. **Scope it.** The pull request template asks for an issue first. Draft one
   like [#305](https://github.com/cihai/unihan-etl/issues/305): fields added and
   removed per version, each removal linked to the decision `diff` prints.
   Update one version at a time, so every change is credited to the right one.

2. **Fix existing defects in their own commits** before starting on fields.

3. **Commit one field at a time**, with every file it touches together, as
   [`189798f`](https://github.com/cihai/unihan-etl/commit/189798f) does:
   - `src/unihan_etl/constants.py`: `UNIHAN_MANIFEST`, under the file `diff`
     names, and a delimiter list if the field is space-delimited.
   - `src/unihan_etl/expansion.py`: an `expand_<field>` with a doctest, if the
     value has parts.
   - `src/unihan_etl/data_files/quick/`: the header line and real rows.
   - `datapackage.json`.
   - `tests/test_expansion.py`: cases built from real rows, like
     `EXPAND_KRSUNIHAN_FIXTURES`. For a removed field, delete its cases.

   Get rows from the release, one per distinct form of the value:

   ```console
   $ uv run --frozen python .agents/skills/update-unihan/unihan.py rows latest kJapaneseOldVariant
   ```

4. **Handle changed fields** from `diff`:
   - `syntax`: make the expander accept every `+` line. `check` only proves the
     forms the data already uses.
   - `delimiter N/A -> space`: add the field to `SPACE_DELIMITED_LIST_FIELDS`.
     Its export turns from a string into a list, so list it as breaking.
   - `delimiter space -> N/A`: keep exporting a list. Turning it into a string
     breaks callers; that is the maintainer's decision, not part of the update.

5. **Prove the tests cover each added field.** `bite` removes it in a temporary
   copy and expects the suite to fail:

   ```console
   $ uv run --frozen python .agents/skills/update-unihan/unihan.py bite kFanqie
   ```

6. **Record it.**
   - `CHANGES`: follow the 0.35.0 entry in that file, without its lead
     paragraph while unreleased. Removals go under `### Breaking changes`.
   - `README.md`: version, date, and the pinned `tr38-NN.html` link, as in
     [`9153fdf`](https://github.com/cihai/unihan-etl/commit/9153fdf).
   - Commit messages: the shape of
     [`7d04ce8`](https://github.com/cihai/unihan-etl/commit/7d04ce8), plus the
     decision link, as in
     [`f399425`](https://github.com/cihai/unihan-etl/commit/f399425).
   - Pull request: the per-field sections of
     [#330](https://github.com/cihai/unihan-etl/pull/330) and the table of
     [#343](https://github.com/cihai/unihan-etl/pull/343), inside the template.

7. **Finish** when `check latest` reports no problems, `export latest` passes
   both with and without the changed fields named, and the gates in
   `.github/CONTRIBUTING.md` pass.

## Gotchas

- **The suite stays green on an incomplete update.** It does not compare the
  manifest with real data, so a missing, misfiled or untested field passes.
- **`test_get_files` can assert a misfiled field.** It hard-codes which file
  holds `kRSUnicode`. When `check` disagrees with it, the test is wrong.
- **Unicode moves fields between files.** A field that exported correctly for
  the last release can export 0 rows for this one, with no code change here.
- **Unversioned URLs move.** `UNIHAN_URL` and the bare `reports/tr38/` always
  serve the newest release, whatever the checkout models. Link
  `tr38-NN.html`; even revision numbers are drafts.
- **TR38's `#ChronologicalListing` covers added and removed fields only.** Use
  `notes` and `diff` for syntax, delimiter and file changes.
- **`expand_field` takes the raw string.** Passing it a value already split on
  spaces raises `AssertionError` for nearly every list field.
- **Plain `uv run` can rewrite `uv.lock`** on a machine whose uv settings differ
  from the maintainer's. Keep the `--frozen`.
- **Read failures with `--reruns 0`.** The default reruns reuse session data the
  first attempt changed, so the last error shown can be a false one.

## Troubleshooting

- **`test_has_valid_zip` and `docs/migration.md` fail together:** two test runs
  shared an empty `~/.cache/unihan_etl`. Run one at a time; `bite` already
  isolates its own.
- **`bite` says the suite already fails with nothing removed:** fix the tests it
  lists first. Until then a failure proves nothing about the field.
- **`TR38 changed its page layout`:** update `Tr38Parser` in `unihan.py`.

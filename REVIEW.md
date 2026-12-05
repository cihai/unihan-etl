# Code and architecture review (`cihai/unihan-etl`)

Posture: `experimental` (pre-1.0 Unicode UNIHAN download, normalization, field
expansion, and CSV/JSON/YAML/Python export library and CLI).

[Posture](https://github.com/cihai/.github/blob/HEAD/CONTRIBUTING.md#posture)
defines `experimental`, `stable` and `private`.

Review the complete change against `<base>`, including untracked files. Report
all findings in one pass without editing files. Follow
[.github/WRITING.md](.github/WRITING.md) and
[cihai/.github/WRITING.md](https://github.com/cihai/.github/blob/HEAD/WRITING.md).

## Module and ecosystem ownership

| Module / package | Owns | Must not own |
| --- | --- | --- |
| `src/unihan_etl/constants.py`, `src/unihan_etl/options.py` | `UNIHAN_MANIFEST`, `UNIHAN_FIELDS`, `INDEX_FIELDS` (`char`, `ucn`), `ALLOWED_EXPORT_TYPES`, and `Options` configuration validation | Import-time filesystem creation or out-of-sync manifest vs field lists |
| `src/unihan_etl/core.py`, `src/unihan_etl/util.py` | `Packager` download, archive extraction, raw line parsing, index prepending, pruning, and format export; UCN conversion helpers | SQLAlchemy session lifecycle, character lookup UIs, or new root-logger reconfiguration inside library APIs |
| `src/unihan_etl/expansion.py` | Structured expansion of multi-value UNIHAN fields into typed dicts/lists for JSON, YAML, and Python exports (while CSV stays flat) | Unchecked `TypeGuard` narrowings or lossy truncation of source/radical tags |
| `src/unihan_etl/cli/` (`__init__.py`, `export.py`, `download.py`, `search.py`, `fields.py`, `files.py`) | Argument parsing, CLI logging setup, and user-facing exit handling | Duplicating `Packager` extraction, field filtering, or `expansion.py` grammar |
| `src/unihan_etl/pytest_plugin.py` | Shipped `unihan_quick_*` and `unihan_full_*` consumer fixtures with `filelock` `pytest-xdist` cache safety | Unsynchronized cache writes or live network calls in offline unit tests |
| Downstream `cihai/unihan-db` and `cihai/cihai` | SQLAlchemy ORM schema (`unihan-db`) and end-user lookup/plugin container (`cihai`) | Re-implementing raw UNIHAN zip/txt parsing owned by `unihan_etl` |

### Adapter versus duplicated rule

`unihan_etl.cli` adapts command-line arguments, logger setup, and exit codes to
`Packager` and `Options`. Block when CLI subcommands re-implement field
filtering, manifest lookups, or multi-value field parsing already owned by
`core.py`, `constants.py`, or `expansion.py`.

### Changing the map

Do not `BLOCK` against `<base>:REVIEW.md`'s prior owner row when a pull request
migrates an invariant cleanly to a single owner, updates callers, tests, and
`REVIEW.md` in the same diff, and states the old and new owner in the pull
request description. Before blocking on placement, state the strongest case
that the change is a valid boundary adapter or ownership transfer and explain
why that case fails.

### Rejected here

- **Manifest and field-list drift or missing index fields**
  (`src/unihan_etl/constants.py`, `src/unihan_etl/core.py`): Adding or renaming
  a UNIHAN field must update `UNIHAN_MANIFEST` and `UNIHAN_FIELDS` together,
  preserve prepended `INDEX_FIELDS` (`char`, `ucn`) on filtered exports, and
  keep CSV flat while JSON/YAML/Python exports expand via `expansion.py`.
- **Unchecked `TypeGuard` narrowings or suppressed static checks**
  (`src/unihan_etl/expansion.py`, `src/unihan_etl/core.py`): Every `TypeGuard`
  or `TypeIs` helper must verify runtime types and literal membership (following
  `is_valid_kstrange_property` in `expansion.py`). Never silence `ty` or `ruff`
  with bare `# type: ignore` or `# noqa`, and restrict broad `Exception` catches
  to the top-level CLI boundary (`Packager.from_cli`, `cli/export.py`,
  `cli/download.py`, `cli/search.py`).
- **In-place dictionary mutation and library logger reconfiguration**
  ([`fb8c16a`](https://github.com/cihai/unihan-etl/commit/fb8c16a)):
  `util.merge_dict` mutates its target mapping in place and `Packager.__init__`
  calls `setup_logger()` on trunk as legacy debt. Copy caller and default
  mappings before merging in new code, keep module imports pure (`NullHandler`
  only), and do not add new handler configuration outside CLI entry points.
- **Unsynchronized fixture caches or live network calls in tests**
  (`src/unihan_etl/pytest_plugin.py`, `tests/`): Keep `unihan_quick_*` and
  `unihan_full_*` cache writes guarded by `_cache_lock` for `pytest-xdist`
  safety and test against offline fixtures rather than `unicode.org`.

## Regression baseline and decision

1. For bug fixes and behavioral changes, prove the regression test fails on
   `<base>` (or on `<pre_fix_head>` when fixing a defect introduced earlier in
   the same open pull request) through `Packager`, `expansion`, or `cli` entry
   points without mocking the owning module under test.
2. Run the production-only revert check (for behavioral changes),
   `uv run ruff check .`, `uv run ruff format . --check`, `uv run ty check .`,
   `uv run py.test`, and the shared `check-workarounds` action in CI.
3. Require temporary upstream workarounds to be declared in
   `.github/workarounds.toml` with a pinned issue URL, a
   `pypi:<pkg>>=<version>` removal predicate (or `issue_only = true` with
   `reason_no_lock`), and the workaround `id` cited in source, verified by the
   shared `check-workarounds` action in CI.
4. Emit `BLOCK` or `NO FINDINGS` (plus optional non-blocking `NOTE` items).
   Every `BLOCK` must cite the file and rule or failing input and state a
   concrete test, command, or code observation that would prove the finding
   wrong.

## Verdict

These rules decide which findings block.

- **Base run**: A finding that code misbehaves shows its check run on `<base>`
  and on the change, with one line of output from each.
- **Existing and separate**: Behavior `<base>` already has does not block.
  Report it as a `NOTE`, unless the change adds a promise the behavior breaks;
  then the broken promise is the finding.
- **Unverified**: A gate nobody ran is unverified. Name the command that would
  run it. It holds the merge until someone runs it, and it does not make the
  verdict `BLOCK`.
- **Behavior defects**: A behavior defect blocks when a caller can reach it in
  a supported environment, or when it breaks a promise in the pull request
  description, a docstring, help text or the changelog. Otherwise it is a
  `NOTE`.
- **Checks and claims**: A weakened check, a rule written in a second place and
  a behavior claimed as tested with no test that bites block whether or not a
  caller reaches them.

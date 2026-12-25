# Model pull request

One pull request covers one Unicode version. Keep the headings and prompts of
`.github/PULL_REQUEST_TEMPLATE.md`. The example shows the summary and the
answers that are particular to a UNIHAN update.

## Title

```text
fields(feat[unicode]): Update to Unicode 16.0
```

## Body

```markdown
Closes #NN

## Summary

- Add `kFanqie` and `kZhuang`.
- Remove `kFrequency`, which Unicode dropped.
- Read a third apostrophe in `kRSUnicode`.

| Field | Change | Source |
| --- | --- | --- |
| `kFanqie` | Added; expands to initial and final | [TR38](https://www.unicode.org/reports/tr38/tr38-37.html#kFanqie) |
| `kZhuang` | Added; expands to reading and whether it is standard | [TR38](https://www.unicode.org/reports/tr38/tr38-37.html#kZhuang) |
| `kFrequency` | Removed (breaking) | [178-C17](https://www.unicode.org/L2/L2024/24006.htm#178-C17) |
| `kRSUnicode` | Third apostrophe expands to `SecondNonChinese` | [TR38](https://www.unicode.org/reports/tr38/tr38-37.html#kRSUnicode) |
| `kAccountingNumeric` | None: one value upstream, still a list here | [TR38](https://www.unicode.org/reports/tr38/tr38-37.html#kAccountingNumeric) |
| `kPhonetic`, `kIRG_GSource` | None: the new syntax already expands | [Changes](https://www.unicode.org/reports/tr38/tr38-37.html#Modifications) |

### 1. Owner and boundary

- Rule changed and module/package that owns it: the UNIHAN field list in `constants.py` and value expansion in `expansion.py`.
- Sibling entry points checked: the CLI and `Packager` both read `UNIHAN_MANIFEST`.
- Why this belongs here: unihan-etl owns how each UNIHAN field is read.

### 2. Failure before the fix

- Failing input: `expand_field("kRSUnicode", "117.6 212'''.0")` raises `AssertionError`.

### 3. Verification and tool disclosure

- `check 16.0.0` reports no problems.
- `export 16.0.0` matches the release, for all fields and for each changed field alone.
- `bite kFanqie` and `bite kZhuang`: the suite fails without either field.
- `ruff check`, `ruff format --check`, `ty check`, and `py.test` pass.
```

## What to copy

- The table has a row for every field `diff` names, including those that need no
  change, so a reviewer can compare the two.
- "None" rows give the reason nothing changed.
- Section 3 lists only what was run on the final commit.

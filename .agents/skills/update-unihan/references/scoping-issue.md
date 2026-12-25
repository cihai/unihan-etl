# Model scoping issue

One issue covers one Unicode version. It says what changed, where Unicode
decided it, and which changes need code. The example moves from 15.1.0 to
16.0.0.

## Title

```text
Update UNIHAN from Unicode 15.1.0 to 16.0.0
```

## Body

```markdown
unihan-etl models Unicode 15.1.0 ([revision 35](https://www.unicode.org/reports/tr38/tr38-35.html#Modifications), 2023-09-01). Unicode 16.0.0 ([revision 37](https://www.unicode.org/reports/tr38/tr38-37.html#Modifications), 2024-07-31) adds two fields, removes one, and changes four.

## Added

| Field | File | Delimiter | Value |
| --- | --- | --- | --- |
| [`kFanqie`](https://www.unicode.org/reports/tr38/tr38-37.html#kFanqie) | `Unihan_Readings.txt` | space | Two characters: initial, then final |
| [`kZhuang`](https://www.unicode.org/reports/tr38/tr38-37.html#kZhuang) | `Unihan_Readings.txt` | space | A reading, with `*` if non-standard |

## Removed

- `kFrequency` ([decision 178-C17](https://www.unicode.org/L2/L2024/24006.htm#178-C17)). Breaking for anyone who exports it by name.

## Changed

- [`kRSUnicode`](https://www.unicode.org/reports/tr38/tr38-37.html#kRSUnicode): a radical can carry a third apostrophe, for a second non-Chinese simplified form. Needs code: `212'''.0` raises `AssertionError`.
- [`kPhonetic`](https://www.unicode.org/reports/tr38/tr38-37.html#kPhonetic): the `x` suffix is gone. No code change; values are kept as strings.
- [`kIRG_GSource`](https://www.unicode.org/reports/tr38/tr38-37.html#kIRG_GSource): `GIDC` locations are four hexadecimal digits. No code change; the location is kept as a string.
- [`kAccountingNumeric`](https://www.unicode.org/reports/tr38/tr38-37.html#kAccountingNumeric): officially one value per character. Keep exporting a list, so callers do not break.

## Fix first

- `kRSUnicode` is listed under `Unihan_RadicalStrokeCounts.txt`, but Unicode publishes it in `Unihan_IRGSources.txt`. Exporting it alone gives no rows.
```

## What to copy

- Every field links to its entry in a numbered revision, so the link still
  matches the text after the next release.
- Each removal links to the decision, not to the release that carried it.
- Each change says whether it needs code, and why.
- Defects that `check` already reports for the current version are listed apart
  from the update.

# Model CHANGES entry and README line

Written for someone who exports the data, not for someone who reads the code.
`NN` is the pull request number.

## CHANGES

Add it to the unreleased section, merging with headings already there. Leave out
a lead paragraph; the maintainer writes that at release time.

````markdown
### Breaking changes

#### `kFrequency` removed (#NN)

Unicode 16.0 [removed `kFrequency`](https://www.unicode.org/L2/L2024/24006.htm#178-C17), so unihan-etl can no longer export it. Drop it from your field list:

```python
# Before
Options(fields=["kDefinition", "kFrequency"])

# After
Options(fields=["kDefinition"])
```

### What's new

#### Unicode 16.0 readings: `kFanqie` and `kZhuang` (#NN)

Exports now include [`kFanqie`](https://www.unicode.org/reports/tr38/tr38-37.html#kFanqie), spellings that give a Middle Chinese pronunciation, and [`kZhuang`](https://www.unicode.org/reports/tr38/tr38-37.html#kZhuang), Zhuang readings. CSV keeps each value as Unicode writes it. JSON, YAML, and Python exports split it into parts:

```json
{"char": "㐁", "ucn": "U+3401", "kFanqie": [{"initial": "他", "final": "紺"}, {"initial": "他", "final": "念"}]}
```

#### `kRSUnicode` reads a third apostrophe (#NN)

Unicode 16.0 marks a second non-Chinese simplified radical with three apostrophes, as in `212'''.0`. It expands to `SecondNonChinese` in {class}`~unihan_etl.expansion.kRSSimplifiedType`.
````

## README

Change the version, release date, and revision together. Take the release date
from the version's own page, such as
<https://www.unicode.org/versions/Unicode16.0.0/>; the date at the top of TR38
belongs to the revision, not the release. Name the unihan-etl version from the
unreleased heading in `CHANGES`:

```markdown
As of v0.35.0, unihan-etl is compatible with UNIHAN Version 16.0.0, released on 2024-09-10 ([TR38 revision 37](https://www.unicode.org/reports/tr38/tr38-37.html#Modifications)).
```

## What to copy

- Breaking changes come first and show the edit the reader has to make.
- Each entry says what a field holds before naming its type or shape.
- The sample is a real export of a real character.
- Changes that needed no code, such as a narrower syntax, are left out.

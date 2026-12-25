# Model commit: remove a field

One commit takes the field out everywhere. The example removes `kFrequency`.

## Message

```text
fields(feat[kFrequency]): Remove for Unicode 16.0

why: Unicode 16.0 removed kFrequency, so the current Unihan.zip has no
rows for it.

what:
- Remove kFrequency from the manifest and datapackage.json
- Remove its header line and rows from the quick test data

See: https://www.unicode.org/L2/L2024/24006.htm#178-C17
```

## Files

- `src/unihan_etl/constants.py`: the manifest entry, and any delimiter list.
- `src/unihan_etl/expansion.py`: the expander and its types, if it has them.
- `src/unihan_etl/data_files/quick/`: the header line and every row.
- `datapackage.json`: the entry.
- `tests/`: the field's own cases.

This prints nothing once the field is gone:

```console
$ git grep kFrequency -- src tests docs README.md datapackage.json
```

## What to copy

- The subject says "Remove", so the log does not read as an addition.
- The link goes to the decision that `diff` prints on its `removed` line.
- `CHANGES` lists it as breaking, because exporting the field by name now fails.

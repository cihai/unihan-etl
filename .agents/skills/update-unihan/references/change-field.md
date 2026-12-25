# Model commit: change how a field is read

For a `syntax` line in `diff` that the expander cannot read yet. The example
teaches `kRSUnicode` a third apostrophe.

## Message

```text
expansion(feat[kRSUnicode]): Read third apostrophe

why: Unicode 16.0 marks a second non-Chinese simplified radical with
three apostrophes. The pattern stopped at two, so U+31DE5, 212'''.0,
raised AssertionError and ended the export.

what:
- Accept up to three apostrophes after the radical
- Add kRSSimplifiedType.SecondNonChinese for the third
- Test U+31DE5

See: https://www.unicode.org/reports/tr38/tr38-37.html#kRSUnicode
```

## Expander

In `src/unihan_etl/expansion.py`, widen the pattern to what the `+` line of
`diff` allows, and give the new form its own name:

```diff
     NonChinese = "NonChinese"
+    SecondNonChinese = "SecondNonChinese"
```

```diff
     if val == "''":
         return kRSSimplifiedType.NonChinese

+    #: Second non-Chinese simplified version of the given radical.
+    if val == "'''":
+        return kRSSimplifiedType.SecondNonChinese
+
     return False
```

```diff
-        (?P<simplified>\'{0,2})\.
+        (?P<simplified>\'{0,3})\.
```

## Test

A row that only the new syntax can read, in the quick test data:

```text
U+31DE5	kRSUnicode	117.6 212'''.0
```

Its entry in `EXPAND_KRSUNIHAN_FIXTURES`, in `tests/test_expansion.py`:

```python
ExpandKRSUnihanFixture(
    test_id="second_non_chinese_radical",
    ucn="U+31DE5",
    expected=[
        {"radical": 117, "strokes": 6, "simplified": False},
        {
            "radical": 212,
            "strokes": 0,
            "simplified": expansion.kRSSimplifiedType.SecondNonChinese,
        },
    ],
)
```

## What to copy

- The message names a real character that failed and how it failed.
- The test row needs the new syntax, so the test fails without the expander
  change.
- Earlier forms keep their tests, so the wider pattern cannot change them.

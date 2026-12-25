# Model commit: add a field

One commit holds every file the field touches. The example adds `kFanqie`, whose
values are separated by spaces and have two parts.

## Message

```text
fields(feat[kFanqie]): Add Unicode 16.0 readings

why: Unicode 16.0 added kFanqie, two-character spellings that give a
Middle Chinese pronunciation.

what:
- List kFanqie under Unihan_Readings.txt and split it on spaces
- Expand each spelling into its initial and final character
- Add it to datapackage.json and the quick test data
- Test a character with one spelling and one with several

See: https://www.unicode.org/reports/tr38/tr38-37.html#kFanqie
```

## Manifest and delimiter

In `src/unihan_etl/constants.py`, the file and the delimiter both come from the
`added` line of `diff`. A field with delimiter `N/A` goes in the manifest only.

```diff
 UNIHAN_MANIFEST = {
     "Unihan_Readings.txt": (
         "kDefinition",
+        "kFanqie",
         "kHangul",
```

```diff
 SPACE_DELIMITED_LIST_FIELDS = (
     "kCowles",
+    "kFanqie",
     "kFenn",
```

## Expander

In `src/unihan_etl/expansion.py`, only for a value with parts. `expand_field`
finds the function by its name and passes it the split list.

```python
class kFanqieDict(t.TypedDict):
    """kFanqie mapping.

    The two characters of a fǎnqiè spelling, which together give a Middle
    Chinese pronunciation.

    Attributes
    ----------
    initial : str
        First character, supplying the initial.
    final : str
        Second character, supplying the final.
    """

    initial: str
    final: str


def expand_kFanqie(value: list[str]) -> list[kFanqieDict]:
    """Expand kFanqie field.

    Examples
    --------
    >>> expand_kFanqie(['力稔'])
    [{'initial': '力', 'final': '稔'}]

    >>> expand_kFanqie(['他紺', '他念'])
    [{'initial': '他', 'final': '紺'}, {'initial': '他', 'final': '念'}]
    """
    return [kFanqieDict(initial=initial, final=final) for initial, final in value]
```

## Test data

In `src/unihan_etl/data_files/quick/Unihan_Readings.txt`, add the field to the
header and copy real rows from `rows`. Columns are separated by tabs.

```text
#	kFanqie
```

```text
U+342D	kFanqie	力稔
U+3401	kFanqie	他紺 他念
```

In `datapackage.json`, beside its alphabetical neighbours:

```json
{
  "name": "kFanqie",
  "title": "",
  "description": "",
  "type": "string",
  "format": "default"
}
```

## Test

In `tests/test_expansion.py`, one case per form of the value. The test reads the
field through the pipeline, then expands the raw string.

```python
class ExpandKFanqieFixture(t.NamedTuple):
    """Fixture for test_expand_kFanqie."""

    test_id: str
    ucn: str
    fieldval: str
    expected: list[dict[str, str]]


EXPAND_KFANQIE_FIXTURES: list[ExpandKFanqieFixture] = [
    ExpandKFanqieFixture(
        test_id="one_spelling",
        ucn="U+342D",
        fieldval="力稔",
        expected=[{"initial": "力", "final": "稔"}],
    ),
    ExpandKFanqieFixture(
        test_id="several_spellings",
        ucn="U+3401",
        fieldval="他紺 他念",
        expected=[
            {"initial": "他", "final": "紺"},
            {"initial": "他", "final": "念"},
        ],
    ),
]


@pytest.mark.parametrize(
    ExpandKFanqieFixture._fields,
    EXPAND_KFANQIE_FIXTURES,
    ids=[f.test_id for f in EXPAND_KFANQIE_FIXTURES],
)
def test_expand_kFanqie(
    unihan_quick_expanded_data: ExpandedData,
    test_id: str,
    ucn: str,
    fieldval: str,
    expected: list[dict[str, str]],
) -> None:
    """Each spelling splits into its initial and final character."""
    item = next(i for i in unihan_quick_expanded_data if i["ucn"] == ucn)
    assert item["kFanqie"] == expected

    assert expansion.expand_field("kFanqie", fieldval) == expected
```

## What to copy

- The field works, and `bite` proves it is tested, at this one commit.
- A field without an expander still gets a test, for the list it exports.
- The message says what the field holds, not only that Unicode added it.

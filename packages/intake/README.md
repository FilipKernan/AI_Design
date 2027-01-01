# intake

Turns what was read from a part's drawings into a checked design. A model reads the drawings and writes the
brief; you confirm it; only then is any CAD written.

## The brief

```yaml
part: bracket
values:
  - name: width
    unit: mm            # default mm
    readings:
      - {value: 40, kind: written, view: front}
      - {value: 42, kind: written, view: top}
```

`kind` is `written` (on a drawing or in your description) or `pixels` (measured from the picture).

| Status | When | Blocks `build` |
| --- | --- | --- |
| `read` | written views agree | no |
| `confirmed` | you settled it | no |
| `conflicting` | views disagree; never averaged | yes |
| `missing` | nothing gives it, or only pixels with no written dimension for scale | yes |
| `guessed` | measured from pixels | yes, until you confirm |

## Use

    uv run intake check brief.yaml          # exit 0 ready, 1 conflict, 2 open or unreadable
    uv run intake confirm brief.yaml width 40

```python
from intake.brief import Brief
from intake.build import build

design = build(Brief.load("brief.yaml"))   # a designcheck Design with one parameter per value
```

Each parameter may change within `min` and `max` (half to one and a half times the value if not given).
Add the CAD with `design.measured` or `design.printable`.

## Not built yet

Reading the images, comparing renders with the drawings, holes and joints as features, angles, and MCP.

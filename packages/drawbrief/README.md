# drawbrief

The spec calls this feature `intake`. That name is taken on PyPI by another package, so this one is `drawbrief`.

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

## Install

Python 3.12 or newer. From this folder: `pip install ../cadcore ../designcheck .` The first two are packages in
this repo that aren't on PyPI, so install them by path. In the repo, `uv sync` does it all.

## Use

    uv run drawbrief check brief.yaml          # exit 0 ready, 1 conflict, 2 open or unreadable
    uv run drawbrief confirm brief.yaml width 40

```python
from drawbrief.brief import Brief
from drawbrief.build import build

design = build(Brief.load("brief.yaml"))   # a designcheck Design with one parameter per value
```

A value you give no `min` or `max` is held: `designcheck` never suggests changing it. Give a range to let it
be changed.
Add the CAD with `design.measured` or `design.printable`.

`confirm` keeps your comments.

## Not built yet

Reading the images, comparing renders with the drawings, holes and joints as features, angles, and MCP.

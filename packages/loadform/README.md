# loadform

The spec calls this feature `topopt`. That name is taken on PyPI by another package, so this one is `loadform`.

It finds a light shape for a box-shaped space from where it is held and what pushes on it, using
[pyMOTO](https://github.com/aatmdelissen/pyMOTO). An overhang filter keeps the shape printable.

**The optimizer's numbers are not proof.** Check the shape with stress analysis and `printcheck`.

## Install

Python 3.12 or newer. From this folder: `pip install ../cadcore .` (`cadcore` isn't on PyPI, so install it by path).

## Use

```python
from loadform.study import Load, Region, Study, optimize

arm = Study("arm", size=(40, 6, 20), cell=1.0,               # mm
            fixed=[Region((0, 0, 0), (0, 6, 20))],           # the wall it hangs from
            loads=[Load(Region((40, 0, 0), (40, 6, 2)), (0, 0, -10))],  # N
            e_mpa=2000, filament="petg",                     # stiffness of your printed material
            fraction=0.4)                                    # share of the space to fill
result = optimize(arm)     # result.mesh is None unless result.report passes
```

    uv run loadform arm.py -o out     # writes out/arm.stl; exit 0 pass, 1 fail, 2 couldn't run

| Input | Means |
| --- | --- |
| `Region(low, high)` | a box; flat ones pick a face or an edge |
| `Load(..., case="drop")` | loads with different case names act at different times |
| `keep_in`, `keep_out` | boxes that stay solid or empty |
| `up` | print direction: `+z` (default), `-z`, `+x`, `-x`, `+y`, `-y` |

| Code | Means |
| --- | --- |
| `T000` | the file couldn't be run |
| `T001` | a load has no solid path to where the part is held |
| `T002` | the shape is in more than one piece |
| `T003` | warning: some cells may need support |
| `T004` | warning: the shape hasn't settled; run more iterations |

## Limits

- Up to 40,000 cells (a 69,000-cell run did not finish in the 6 minutes it was given). Above 12,000, every side needs an even number of cells.
- On a cloud test machine (Linux), 60 iterations took 13 s for 4,800 cells and 3.4 min for 32,768.

## Not built yet

Weaker layer bonds (the material is equally stiff in every direction), a stress limit, a minimum wall
from `printcheck`, trying several print directions, mesh-shaped spaces, MCP, and the spec's 240,000 cells.
Not compared with a published result or a printed part.

# organicpart

The spec calls this feature `hybrid`. That name is taken on PyPI by another package, so this one is `organicpart`.

It joins an organic body with solid pads, takes out the empty spaces, and cuts exact holes last:
`(body + keep_in) - keep_out - cutters`.

## Install

Python 3.12 or newer. From this folder: `pip install ../cadcore .` (`cadcore` isn't on PyPI, so install it by path).

## Use

```python
from build123d import Cylinder
from organicpart.part import Recipe, build

arm = Recipe("arm", body, keep_in=[Cylinder(15, 7)], keep_out=[motor_space], cutters=[Cylinder(11, 40)])
result = build(arm)          # result.mesh is None unless result.report passes
```

    uv run organicpart arm.py -o out     # writes out/arm.stl; exit 0 pass, 1 fail, 2 couldn't run

Shapes are trimesh meshes or build123d shapes, in mm. `tol` (default 0.01 mm) applies to build123d shapes;
a mesh you pass in keeps its own facets.

| Code | Means |
| --- | --- |
| `H001` | an input is open or inside out |
| `H002` | a pad and an empty space overlap |
| `H003` | nothing is left |
| `H004` | the result is in more than one piece |
| `H005` | the result isn't watertight |
| `H006` | warning: a cutter or empty space removes nothing |
| `H007` | warning: the part has a sealed cavity |

Solids that overlap inside one input are joined. `tol` must be at least 0.001 mm.

## Not built yet

Distance-function bodies, 3MF, MCP, and printing a seat to calibrate its clearance.

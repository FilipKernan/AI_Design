# printtune

The first slice of the spec's print optimization loop. It slices candidates with PrusaSlicer, reads the G-code
back, and keeps the one that uses the least plastic.

**There is no strength model yet.** The ranges you give are the strength limits, so set the lowest infill and
wall count you trust.

## Install

Python 3.12 or newer and [PrusaSlicer](https://github.com/prusa3d/PrusaSlicer). From this folder:
`pip install ../cadcore ../printcheck .`

## Use

```python
from build123d import Box
from printtune.tune import Tune

plate = Tune("plate", part=lambda t: Box(40, 20, t), params={"t": (3, 8)},
             accept=lambda mesh, params: params["t"] >= 4,   # your own requirements
             printer="prusa_mk3", filament="petg",
             densities=(15, 40), walls=(2, 4),
             load_axis="x")                                  # never stand this axis up
```

    uv run printtune plate.py -o out     # writes out/plate.stl and out/plate.settings.json

- It changes: your part's parameters, which way up, infill pattern and density, and walls.
- `printcheck` and the bed drop candidates before anything is sliced.
- Print time is reported only with `--config`, your own PrusaSlicer settings file. With it, your file sets the
  layer height, temperatures and bed; only infill, walls and support are changed.
- `turn` in the settings file is the rotation from the part as drawn to how it is printed.

| Code | Means |
| --- | --- |
| `M000` | the file couldn't be run |
| `M001` | nothing in the ranges is acceptable |
| `M002` | the G-code doesn't add up to the slicer's total within 2% (unknown) |
| `M003` | the slicer failed on some or all candidates |
| `M004` | your part function failed for some or all values |
| `M005` | the shape isn't watertight |
| `M006` | warning: curved tops weren't used, and why |
| `M007` | warning: curved tops are used; they are experimental |

## Curved top layers (Bambu P1P only)

Set `curved=True`. Everything is then sliced by [PancakeSlicer](https://github.com/ZimengXiong/PancakeSlicer)
(AGPL-3.0), which runs in its own container with no network. Install Docker, then:

    docker pull ghcr.io/zimengxiong/pancakeslicer@sha256:6908b52b274282f8dc02c6f6328c68b226ab2d2965c51268a4423ba3b679e37d

The lightest candidate is sliced flat and curved. Curved is used only if its top surface error is at least 20%
lower, it takes no more than 5% more plastic, the head check ran and found no hit. You get `<name>.gcode`.
PancakeSlicer lays no support with curved tops, so a part that needs support stays flat.

**The head model is an estimate and not calibrated on your printer, and nothing here has been printed.**
Check the G-code preview and stay with the print.

## Not built yet

Stiffness from the infill paths, stress analysis of finalists, keeping chosen faces (seats, pads, seams) flat
on a part with curved tops, simulation scores, reading `params.yaml`, and MCP.

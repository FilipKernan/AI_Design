# cadstack (working name)

Python CAD tools for 3D-printed robots. So far: the foundation, `printcheck`, `designcheck` (with clash checks in motion) and the fit coupons.
Contributions follow red-green TDD; see [CLAUDE.md](CLAUDE.md).
Tested on Linux with Python 3.13. Lengths are millimetres; gaps are across the diameter.

## Install

Install [uv](https://docs.astral.sh/uv/), then:

    brew install eigen boost # macOS only, to build the sketch solver
    uv sync                  # core tools and tests
    uv sync --group full     # adds MuJoCo, pyMOTO, planegcs and the rest of the planned stack
    uv run pytest

## 1. Print a fit coupon

    uv run fits coupon --config config/coupon_first.yaml --printer p1p --filament petg

This writes STL and STEP files and a blank measurement sheet to `out/`. Import the STLs already the right way up,
and leave hole or XY compensation in the slicer the same as for your real parts. **Print each file three times.**
Edit the config to match the parts you own.

## 2. Measure

Each feature is labelled with its nominal size and how much was added to it. Fill in `measured` in the sheet, in mm.
`feel` is an optional note (press, snug, sliding, loose or none) from trying the real part. It is not used in the maths yet.

## 3. Learn, then size

    uv run fits learn out/p1p_petg_measurements.csv
    uv run fits size 21.98 --fit press --printer p1p --filament petg

`size` takes the real part's measured size and returns the size to draw, with its source. It refuses (exit 1; bad input exits 2) when:

- repeat prints vary more than the fit allows
- there are fewer than three repeats
- the size is more than 0.5 mm outside what you tested

A loose hole in a direction you haven't tested is the one exception: it returns a labelled guess.

Without a calibration it still answers, but marks the result `"calibrated": false`. **Those are guesses.**
The gaps in `packages/fits/src/fits/data/fits.yaml` are starting guesses too.

## Motor mount

    uv run python -m parts.motor_mount

Change sizes in `config/motor_mount.yaml`. The defaults are nominal NEMA 17 sizes, so measure your motor first.
Print it as exported, motor plate down. The motor bolts to that flat outer face.

## Layout

| Folder | Holds |
| --- | --- |
| `packages/cadcore/` | [Shared reports, joints, units and profiles](packages/cadcore/README.md) |
| `packages/printcheck/` | [Is this part printable?](packages/printcheck/README.md) |
| `packages/designcheck/` | [Does this design meet its requirements?](packages/designcheck/README.md) |
| `packages/sketchsolve/` | [Sketches defined by constraints](packages/sketchsolve/README.md) |
| `packages/drawbrief/` | [Drawings to a confirmed design](packages/drawbrief/README.md) |
| `packages/robotexport/` | [URDF, MJCF and SDF files](packages/robotexport/README.md) |
| `packages/looplink/` | [Closed-loop mechanisms](packages/looplink/README.md) |
| `packages/organicpart/` | [Organic bodies with exact holes](packages/organicpart/README.md) |
| `packages/fits/` | Fit coupons and drawn sizes |
| `config/` | Your sizes |
| `parts/` | Parametric parts |
| `calibration/` | Learned printer errors, created by `fits learn` |
| `tests/` | Fit and motor mount tests. Each package also has its own `tests/` |

## MCP

`printcheck-mcp`, `designcheck-mcp` and `fits-mcp` give Claude and other LLM apps the same checks as the command line.

## Vibration

`modecheck` finds a part's natural frequencies and warns when a motor would drive one. It needs Gmsh and CalculiX.

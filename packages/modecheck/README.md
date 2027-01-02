# modecheck

Vibration: a part's natural frequencies, and whether a motor would drive one of them.

## Install

Python 3.12 or newer. From this folder: `pip install ../cadcore .`. It runs [Gmsh](https://gmsh.info) and
[CalculiX](http://www.calculix.de) (both GPL) as separate programs; install them yourself
(Ubuntu: `apt install gmsh calculix-ccx`), or point `MODECHECK_GMSH` and `MODECHECK_CCX` at them.

## Use

```python
import trimesh
from modecheck.modes import Box, Mass, Motor, Study

study = Study("mount", part="mount.step",
              held=[Box((-1, -1, -1), (41, 41, 0.1))],              # the face bolted down
              masses=[Mass(25, Box((10, 10, 30), (30, 30, 34)))],   # a 25 g camera on top
              motors=[Motor("wheel", rpm=3000)])                    # shakes at 50 and 100 Hz
```

`modecheck mount.py` checks every study in the file (`--json` for data). `modecheck-mcp` has `check_vibration`.

- A mode within 20% of a motor's turning speed or twice it fails (`V001`). Change `harmonics` or `margin`.
- The part is solved on two meshes. If a frequency moves over 5% between them, or the finer mesh has not much more to it, the answer is
  unknown (`V002`). `size` is brought down to the part's smallest dimension if it is larger.
- Stiffness comes from PolyLite PETG's data sheet (2117 MPa). For other filaments give `modulus`.

| Code | Means |
| --- | --- |
| `V000` | the input couldn't be read (unknown) |
| `V001` | resonance |
| `V002` | the mesh is too coarse (unknown) |
| `V003` | not enough modes to reach the motors' speeds (unknown) |
| `V004` | it couldn't be solved, such as a missing program or a box that misses the part (unknown) |
| `V005` | no motor was given (unknown) |

## Limits

- **Nothing has been compared with a printed part.** The solver matches beam theory within 2%.
- The part is taken as solid and equally stiff in every direction. Infill, layer lines, loose screws and soft
  mounts all move the real frequencies, so a pass is a first filter.
- One part at a time, held rigidly. No assemblies, damping, or response size.

# printcheck

Checks a 3D-printed part before you slice it. Every problem comes with a measured value, its limit and a location, so you or an LLM can fix it.

![A motor bracket before and after fixing the reported problems](examples/bracket_check.png)

## Install

Python 3.12 or newer. From this folder:

```bash
pip install ../cadcore ".[cad,mcp]"   # cad: build123d and STEP files, mcp: LLM tools
```

`pip install ../cadcore .` alone handles STL, 3MF, OBJ and PLY files. `cadcore` is the shared package in this repo. It isn't on PyPI, so install it by path, as here.

## Use

```python
from printcheck import check, load_filament, load_printer

report = check(part, "bambu_p1p", "petg")            # part: build123d shape, mesh or file path
report = check(part, "prusa_mk3", "pla", nozzle_diameter=0.6, layer_height=0.3)
report = check(part, load_printer("bambu_p1p", enclosed=True),
               load_filament("petg", max_overhang_angle=50))
print(report)
```

```bash
printcheck bracket.step -p prusa_mk3 -f petg
printcheck bracket.stl -p bambu_p1p -f my_filament.yaml --nozzle 0.6 --json
printcheck --list
```

The command exits with 0 for pass, 1 for fail and 2 for unknown or bad input. `--json` is the [shared report](../cadcore/README.md) with the measurements beside it.

**Slicing.** `--slice` (or `slice=True`) also runs [PrusaSlicer](https://github.com/prusa3d/PrusaSlicer), if installed, for filament and support weight. For print time, export your profile from PrusaSlicer (File > Export > Export Config) and pass it:

```bash
printcheck bracket.stl -p prusa_mk3 -f petg --slicer-config my_mk3.ini
```

**With Claude Code:** `claude mcp add printcheck -- printcheck-mcp`

## What it checks

| Check | Measures | Limit comes from |
| --- | --- | --- |
| `overhang` | Downward surfaces past the overhang angle that are too wide to bridge, in mm² | Filament |
| `orientation` | A way up that needs at least 30% less support | Printer and filament |
| `min_wall` | Thinnest upright wall | 2 × nozzle diameter |
| `min_floor` | Thinnest horizontal section | 3 × layer height |
| `bed_fit` | Size, rotation on the bed, blocked corners | Printer |
| `filament` | Nozzle and bed temperature, open-printer warping | Printer and filament |
| `layer_height` | Layer height against nozzle | 0.8 × nozzle diameter |
| `mesh` | Holes in the surface | Must be closed |

An **error** won't print as designed. A **warning** needs a look.

## Your own printer or filament

Pass a YAML file, a dict, or override single values as above.

```yaml
# printer
name: My printer
build_volume: [220, 220, 250]     # mm
nozzle_diameter: 0.4              # mm
max_nozzle_temp: 260              # deg C
max_bed_temp: 100                 # deg C
enclosed: false
excluded_areas: []                # mm, [x0, y0, x1, y1] each
```

```yaml
# filament
name: My PETG
density: 1.27                     # g/cm3, sets mass
nozzle_temp: 250                  # deg C
bed_temp: 80                      # deg C
max_overhang_angle: 45            # deg from vertical that prints without support
needs_enclosure: false
max_bridge: 10                    # mm, longest gap it crosses without support
```

Built-in filament values are generic starting points. Use the numbers on your spool, and set `max_overhang_angle` and `max_bridge` from test prints.

## Limits of this version

- Orientation advice looks only at support. Parts are weaker between layers, so check the load direction yourself.
- Slicing uses PrusaSlicer for every printer. For a Bambu printer, treat the weights as estimates.
- Thickness is sampled, so a very small thin spot on a large part can be missed.
- `solid_mass_g` assumes 100% infill. Use slicing for real filament weight.

## Develop

```bash
uv run pytest packages/printcheck/tests    # from the repo root
```

Apache-2.0.

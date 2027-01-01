# designcheck

Compiler-style errors for mechanical designs. Write down what must be true, and every edit gets checked against it.

```text
error[D020]: ground clearance under the motor plate: not met
  --> balancer.py:33
   |
33 | d.require(clearance >= 12 * mm, "ground clearance under the motor plate")
   |
   = note: needs >= 12 mm, but it is 8.85 mm
   = help: change `wheel_diameter` from 70 mm to 77 mm
```

Each suggested value is checked first: it meets this limit, tolerances included, and doesn't break any that pass now.

## Install

Python 3.12 or newer. From this folder: `pip install ../cadcore .` Add `../printcheck` for `printable` checks, and build123d for the example. `cadcore` isn't on PyPI, so install it by path.

## Use

```python
from designcheck import Design, mm

d = Design("mount")
hole = d.param("hole", 22.2 * mm, min=22 * mm, max=23 * mm, tol=0.1 * mm, step=0.05 * mm)
plate = d.param("plate", 30 * mm, min=25 * mm, max=60 * mm, tol=0.2 * mm, step=1 * mm)

d.require((plate - hole) / 2 >= 3 * mm, "wall around the bearing")    # this design, within tolerance
d.prove(plate <= 60 * mm, "fits the housing")                         # every allowed design
d.measured("volume", volume_fn, unit=mm**3, equals=formula, within=50 * mm**3)  # the CAD agrees with the maths
d.printable("mount", part_fn, printer="prusa_mk3", filament="petg")   # printcheck
```

```bash
designcheck mount.py            # everything
designcheck mount.py --fast     # skip geometry, for use after every edit
designcheck mount.py --json     # for tools and LLMs
designcheck --explain D021
```

The command runs the file you give it, so only check files you trust. It exits with 0 for pass, 1 for fail and 2 for unknown or bad input. `--json` is the [shared report](../cadcore/README.md) with source lines beside each finding.

## Clashes in motion

Needs the `clash` extra: `pip install ../cadcore ".[clash]"`.

```python
from designcheck.clash import RotatingJoint, check_clashes

shoulder = RotatingJoint("shoulder", parent="base", child="arm", axis=(0, 0, 1), limits=(-90, 90),
                         play=0.2, bearing_spacing=20)      # mm, from your fit coupon
report = check_clashes({"base": base, "arm": arm}, [shoulder], gap=1.0, print_error=0.2)
print(report)  # arm hits base from 41.0° to 49.0° of shoulder, ...

d.moves("lift", lambda p: (parts_for(p), [shoulder]))      # or as part of a Design
```

- Parts are build123d shapes or watertight meshes, placed where they sit with every joint at 0°.
- Every pair is checked. Pairs in `touching=` or `sliding=` may share a surface but not volume. They are checked
  at steps of 0.5 mm of travel, so the report says `sampled`.
- Put a joint's `origin` midway between its bearings: play tilts the part about that point.
- **One joint between two parts:** the joint advances by `spare gap / reach`, so nothing hides between samples.
- **Two or more:** 500 random poses plus the limit corners. This can miss a clash, and the report says `sampled`.
- **Not yet:** closed loops, overlap depth, and naming the dimensions behind a clash.

## What is checked, in order

| Pass | Question | Like |
| --- | --- | --- |
| Units | Do the formulas make sense? | A type checker |
| Conflicts | Can the requirements all be true at once? | Rust's "conflicting requirements" |
| Values | Do these values meet them, within tolerance? | A failed compile, with a suggested fix |
| Claims | Is it true for every allowed design? | A Lean theorem, or a counterexample |
| Geometry | Does the real CAD agree, will it print, and do moving parts clear? | Tests |

Geometry waits until the earlier passes are clean.

## For an LLM

Add this to the project's `CLAUDE.md`:

```text
After every edit to a design file, run `designcheck <file> --fast --json`. Fix every error before
going on. Never loosen or delete a `require` or `prove` line without asking. When it is clean, run it
again without --fast.
```

## What a proof means here

The [Z3](https://github.com/Z3Prover/z3) solver proves statements about your **formulas**, not about the physical part. If a formula is wrong, the proof is worthless, so tie formulas to the CAD with `measured(equals=...)`. That comparison is made at the current values only. `prove` covers every value in each parameter's range, but does not
add the tolerances on top of it.

Formulas can use `+ - * /` and whole-number powers. Sine, square root and similar aren't supported yet. If the solver runs out of time it reports D031, never a pass.

## Develop

From the repo root: `uv run pytest packages/designcheck/tests`

Apache-2.0.

## MCP

Install with the `mcp` extra and run `designcheck-mcp`. It has `check_design` (which runs the file) and
`check_clashes` (part mesh files and joints). Verdicts match the command line's.

## Parameter sweep

`designcheck part.py --sweep` (or the `sweep_design` MCP tool) builds the geometry with each parameter at its
limits, at the corners of the ranges and at 10 random sizes. It also runs the normal check at the sizes as
written. Other sizes that break a requirement are skipped, and the report says how many were built.
Passing covers only the sizes tried.

| Code | Means |
| --- | --- |
| `D080` | building or measuring raised an error at some size |
| `D081` | a geometry check fails at some size |
| `D082` | there was nothing to build, or fewer than 5 sizes (unknown) |
| `D083` | a check couldn't be decided at some size, or a tool is missing (unknown) |

## Hand calculations

`designcheck.formulas` has the sums a model should not do itself: cantilever stress and sag, the torque to
hold a mass or climb a slope, and a thread's pull-out force. Each result carries its formula and inputs.
`judge(calc, Limit(value, unit, source), safety)` fails one without the margin (`D090`), and is unknown
where the formula doesn't hold (`D091`). A pull-out needs a safety factor of 3 or more, since its formula is an
upper estimate. Also the `calculate` MCP tool; there is no command for it yet.

```python
from designcheck.formulas import Limit, cantilever_stress, judge
stress = cantilever_stress(force=10, length=100, width=10, thickness=5)   # 24 MPa
print(judge(stress, Limit(50.8, "MPa", "PolyLite PETG data sheet V5.4, printed flat"), safety=2))
```

These are for straight, simple shapes. Printed strength depends on your filament and settings, so test it.

## Tolerance odds

`designcheck part.py --odds` (or the `tolerance_odds` MCP tool) draws every toleranced parameter at once,
evenly across plus or minus its tolerance, 10,000 times. Under 99% meeting every requirement is `D092`;
nothing to vary or meet is `D093` (unknown). It also runs the normal check at the sizes as written, without
tolerances. The odds themselves count the requirements only, not the geometry checks.

## Assembly access

`d.accessible("name", lambda p: {"parts": ..., "screws": [...], "inserts": [...]})` in a design, or the
`check_access` MCP tool, checks that a straight hex key (M2 to M8) reaches each screw (`D100`) and that each
part can slide into place (`D101`). A part's way in is a straight line, sampled every 1 mm, so a thin
obstacle can slip between samples. L-shaped keys, spanners and bent paths are not covered.

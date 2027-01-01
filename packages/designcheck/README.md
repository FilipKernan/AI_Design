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

Python 3.12 or newer. From this folder: `pip install .` Add printcheck for `printable` checks, and build123d for the example.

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

The command runs the file you give it, so only check files you trust. It exits with 0 for no errors, 1 for errors and 2 for bad input.

## What is checked, in order

| Pass | Question | Like |
| --- | --- | --- |
| Units | Do the formulas make sense? | A type checker |
| Conflicts | Can the requirements all be true at once? | Rust's "conflicting requirements" |
| Values | Do these values meet them, within tolerance? | A failed compile, with a suggested fix |
| Claims | Is it true for every allowed design? | A Lean theorem, or a counterexample |
| Geometry | Does the real CAD agree, and will it print? | Tests |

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

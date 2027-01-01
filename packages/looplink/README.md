# looplink

The spec calls this feature `linkage`. That name is taken on PyPI by another package, so this one is `looplink`.

Mechanisms whose links form closed loops. This first part covers rigid links joined by hinges: one loop or
several, flat or 3D, with one motor or more, and flexing strips in place of hinges.

## Install

Python 3.12 or newer. From this folder: `pip install ../cadcore .` (`cadcore` isn't on PyPI, so install it by path).

## Use

```python
from cadcore.joint import Closure, RotatingJoint
from looplink.mechanism import Linkage

lift = Linkage("lift", ["ground", "left", "coupler", "right"],
               [RotatingJoint("a", "ground", "left", (0, 1, 0), (-90, 90)),
                RotatingJoint("b", "left", "coupler", (0, 1, 0), (-180, 180), origin=(0, 0, 40)),
                RotatingJoint("d", "ground", "right", (0, 1, 0), (-90, 90), origin=(80, 0, 0))],
               [Closure("c", "coupler", "right", origin=(80, 0, 40), axis=(0, 1, 0))],
               drivers=["a"])

pose = lift.solve({"a": 30})          # every joint's angle; NoSolution if the loops can't close
print(lift.check({"a": (-60, 60)}))   # can it close, is anything loose, where does it jam
```

- Links are drawn assembled, with every joint at 0.
- A loop left open by more than 0.001 mm is an error, never a nearest guess.
- Solving walks in 2° steps from the drawn position, carrying on the way it was going.
- Past a lock-up it can go either way. `pose.past_lock_up` says so, and `check` reports unknown.
- The limits of driven joints, undriven joints and closures all count.

| Code | Means |
| --- | --- |
| `L001` | the loops can't close somewhere in the range |
| `L002` | near lock-up (warning) |
| `L003` | something can move with every motor held still |
| `L004` | the range goes through a lock-up (unknown) |
| `L005` | a joint or closure would pass its limits |

`check` samples 13 positions of each motor (5 with three or more), so it can miss a problem between them.

## Flexing joints

A thin printed strip that bends instead of turning. Draw the mechanism with a hinge where the strip goes,
then say what the strip is:

```python
from looplink.flexure import Strip, check_flexures

strip = Strip(thickness=0.8, length=40, width=8, along=(1, 0, 0))   # mm; `along` is its length, z is up on the bed
print(check_flexures(lift, {"a": (-20, 20)}, {"a": strip}))
strip.length_for(30)   # 20.9 mm keeps 30 degrees at 1% strain
strip.torque(30)       # N·mm the motor works against, if it bends evenly
strip.push(30)         # its shape and peak strain when a force at the end bends it
```

- Strain is judged for an even bend. A push at one end about doubles the peak, and is a warning.
- The stiffness is from PolyLite PETG's data sheet (2100 MPa, printed flat). Pass `modulus` for your filament.
- The 1% limit is a starting value. **No printed strip has been tested, and its life in bends is unknown.**

| Code | Means |
| --- | --- |
| `F001` | too much strain |
| `F002` | fine only if it bends evenly (warning) |
| `F003` | it would bend across its layers |
| `F004` | it is never straight, and PETG creeps (warning) |
| `F005` | part of the range couldn't be reached (unknown) |
| `F006` | the range goes through a lock-up (unknown) |
| `F007` | a push at one strip's end couldn't be worked out (unknown) |

## Not built yet

Sliding joints, ball ends, gears and belts, fitting link lengths with Optuna, clash and play checks for loops, and MCP.
For flexing joints: one-piece mechanisms, a MuJoCo export of the strip, and the shift of the pivot as a strip
bends (the loops are solved with a fixed hinge).

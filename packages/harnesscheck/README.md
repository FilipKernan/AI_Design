# harnesscheck

Checks a robot's wiring before you solder it.

```python
from harnesscheck import Fuse, Harness, Load, Supply, Wire

h = Harness("bot",
    devices=[Supply("battery", voltage=11.1, max_current=10), Fuse("f1", rating=3),
             Load("motor", current=1, peak=2, voltage=(9, 12.6))],
    wires=[Wire("feed", "battery.+", "f1.in", awg=20, length=20),
           Wire("red", "f1.out", "motor.+", awg=20, length=200),
           Wire("black", "motor.-", "battery.-", awg=20, length=200)])
```

    harnesscheck bot.py --wireviz out/

## What is checked

| Code | Check |
|------|-------|
| W001-W005 | every load is wired both ways and the right way round; no short; the file loads; no series supplies |
| W010-W012 | voltage at each load with every peak at once; supply current |
| W020-W022 | wire current against the derated rating; connector contact rating |
| W030-W033 | fuse blows in use, is too big for its wire, is bypassed; unfused wires |
| W040-W042 | ngspice solves the same circuit and must agree within 1 mV |
| W050-W054 | wires across joints: long enough in every sampled pose, bend radius, wires with no path |

## Where the numbers come from

- Current ratings and bundle factors: ECSS-Q-ST-30-11C Rev.2, tables C-3 and 6-41 (a space standard, so on the
  safe side). The table is for an 80 K rise; a smaller allowed rise scales the current by its square root. That suits wire in air; in vacuum, where the
  table was made, it may allow up to about a quarter too much.
- Resistance: annealed copper (IACS), at the hottest temperature the wire may reach.
- Bend radius at a moving joint: 10 times the outer diameter
  ([igus](https://www.igus.eu/info/unharnessed-cables-bend-radius)).

## Limits

- ngspice checks the sums, not the wiring description: a wrong current figure passes both. Measure real draws.
- Supplies in series are unknown; model the pack as one supply.
- DC only. No signal integrity or interference.
- Stranded wire has a few percent more resistance than the solid figure used.
- Fuses are compared with continuous current, not their time curve against peaks.
- Wires crossing a loop-closing joint are not supported.
- A path is straight lines between points. Clashes between wires and parts are not checked.

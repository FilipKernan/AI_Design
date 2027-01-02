# Features still to build

One pull request per major feature, built with red-green TDD. Order follows the spec's milestones.

Status: **Review** = code exists and is in a pull request. **Partial** = some of it exists. **To do** = not started.

## Version 1

| # | Feature | Still needed | Status |
|---|---------|--------------|--------|
| 1 | Foundation: lockfile, CI, motor mount | Print the mount and check it fits | Review |
| 2 | `printcheck`: printability checks | Gate: Claude fixes a bad bracket from the report alone. Compare time and grams with the slicer app | Review |
| 3 | `designcheck`: requirements, units, proofs | Typed interfaces (NEMA 17 vs 23), sine and square root | Review |
| 4 | `fits`: coupons and fit sizing | Your printed coupons and measurements | Review |
| 5 | Clash checks in motion (own milestone with fits) | Overlap depth, naming the dimensions behind a clash, guarantee for 2-3 joints | Review |
| 6 | Shared joint definition | Bearing pair, fits on the joint, hard stops, keep-out shapes | Partial |
| 7 | `sketchsolve`: sketch constraints | Ellipses and splines. Lines, arcs, circles, conflicts and flips are done | Review |
| 8 | `drawbrief` (the spec's `intake`): drawings + short description to a design | The brief, confirm and parameters are done. Still: reading the images, render-and-compare, holes and joints as features, angles, MCP, gate on a sketched bracket | Partial |
| 9 | `robotexport`: MJCF, URDF, SDF | Done and tested in MuJoCo, loops included. Still: open in RViz and Gazebo; sliding joints; MCP. `sw2robot` was tried: no SDF | Review |
| 10 | `looplink` (the spec's `linkage`): closed loops | Hinged loops solve and are checked (flat one-loop and several, two motors). Still: sliding and ball joints, gears, link-length fitting, loop clash and play, a 3D loop example, the printed four-bar | Partial |
| 11 | `linkage`: flexing joints (`looplink.flexure`) | Strain, layer direction, creep and large-bend checks done. Still: MuJoCo export, one-piece mechanisms, pivot shift, printed strips and bend tests | Partial |
| 12 | `organicpart` (the spec's `hybrid`): organic bodies with exact holes | Mesh bodies, pads, empty spaces and cutters done. Still: distance-function bodies, 3MF, MCP, a printed 608 seat | Review |
| 13 | `loadform` (the spec's `topopt`): topology optimization | Box spaces, load cases, pads, spaces and the overhang limit done. Still: weak layer bonds, stress limit, minimum wall, mesh spaces, MCP, 240,000 cells, a published-result comparison, a printed arm | Partial |
| 14 | `printtune`: print optimization loop | Tunes parameters, orientation, infill and walls; reads the slicer's G-code. Still: strength or stiffness score, stress analysis of finalists, simulation, `params.yaml`, MCP | Partial |
| 15 | Non-planar (curved) top layers, used by the optimizer | PancakeSlicer slices without its web page; `printtune` uses curved tops when they score better (P1P). Still: keeping chosen faces flat, a planted head collision, a printed cover | Partial |

## Needed by version 1, across features

| Feature | Status |
|---------|--------|
| Every check callable from Python, command line and MCP (`printcheck`, `designcheck`, `fits` and clashes have MCP tools; the newer packages don't yet) | Partial |
| Physics goes to calculators: tested formula library (`designcheck.formulas`). Still: motor heating, bolt patterns, a command | Partial |
| Parameter sweep (`designcheck --sweep`) | Review |
| Local model setup and a test set of about 20 parts | To do |
| Rolling robot checks: carried items, removable tool path, weight budgets, sensor views, magnetic hold, swappable sensors, owned-parts list | To do |
| Assembly access (can a tool reach each screw), tolerance odds (`designcheck --odds`). Straight keys and straight insertion paths done | Review |
| Stress analysis (Gmsh + CalculiX), MuJoCo robustness tests | To do |
| Before public release: contribution guide, package names (`cadcore`, `printcheck`, `designcheck`, `sketchsolve` are unclaimed on PyPI, as are `drawbrief`, `robotexport`, `looplink`, `organicpart`, `loadform`, `printtune` and `modecheck`: reserve or rename), Windows and macOS tests | Partial |

## Added after version 1 planning

| Feature | Status |
|---------|--------|
| Vibration analysis (`modecheck`): natural frequencies and motor resonance. Still: assemblies, response size, printed-layer stiffness, a measured part | Partial |
| Wiring (`harnesscheck`): current, voltage drop, fuses, wires across joints, checked against ngspice. Still: wire-to-part clashes, loop joints, wire mass in robot export, a measured robot | Partial |

## Design rules and review follow-ups

| Item | Status |
|------|--------|
| Small `core` package (joint, units, report, profiles) with an import-linter check in CI | Review |
| One report shape and exit codes 0, 1, 2 across `printcheck`, `designcheck`, `fits`, `sketchsolve` | Review |
| One set of printer names and build volumes in `core` | Review |
| Engraved coupon labels fail `printcheck`'s wall check: needs a printed coupon to settle | To do |
| A part floating above the rest is only a `printcheck` warning | To do |
| `fits learn` replaces a calibration with only the sheets given | To do |
| CI does not install PrusaSlicer, so the slicer tests are skipped there | To do |
| Coarse hand-made meshes in a close fit are reported as overlapping | To do |
| A clean contact sweep takes about 60 s on a 60 mm-radius bore | To do |

## Later or on hold

- McMaster-Carr part import (on hold)
- Load cell rig
- microgen lattices: only if the optimizer can't use the slicer's own infill
- Out of scope: CNC toolpaths, a mouse-driven editor, T-splines, formal tolerance drawings

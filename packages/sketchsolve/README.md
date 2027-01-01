# sketchsolve

2D sketches defined by constraints. [PlaneGCS](https://github.com/spookylukey/planegcs), FreeCAD's solver (LGPL-2.1+),
finds the shape, and build123d turns it into a face.

**macOS:** planegcs has no ready-made build there, so run `brew install eigen boost` before `uv sync`.

```python
from sketchsolve import Sketch

s = Sketch()
s.point("a", 0, 0, fixed=True)          # other positions are a rough first guess
s.point("b", 37, 2)
s.point("c", 39, 18)
s.point("d", -1, 21)
for name, p, q in (("bottom", "a", "b"), ("right", "b", "c"), ("top", "c", "d"), ("left", "d", "a")):
    s.line(name, p, q)
s.horizontal("bottom"); s.horizontal("top"); s.vertical("right"); s.vertical("left")
s.distance("a", "b", "width")           # a number, or the name of a parameter
s.distance("b", "c", "height")
s.profile(["bottom", "right", "top", "left"])

face = s.solve(width=40, height=20).face()
```

- **Geometry:** points, lines, circles, and arcs running anticlockwise.
- **Constraints:** `horizontal`, `vertical`, `parallel`, `perpendicular`, `angle`, `tangent`, `equal`, `radius`,
  `distance`, `offset`, `line_distance`, `coincident`, `point_on`, `symmetric`.
- **Verdicts:** `pass`, `fail` or `unknown`. Clashing constraints are named and loose points are listed. If the
  solver just finds no answer, that is `unknown`, not a conflict. `face()` refuses anything but a pass.
- **Nothing kept between calls:** pass `start=earlier_result` to begin from a previous shape. If one jump fails, it
  walks there in steps from that shape, or from the rough sketch.
- **Refused:** open outlines, outlines with no area, crossing or outside holes, and an outline that winds the opposite
  way from the rough sketch. Other mirrored answers are not detected.
- **Round parts:** `s.profile("circle_name")`.
- **In a design:** `d.sketch("plate", s, lambda p: {"width": p.width})` reports D070 to D073.

Not yet: ellipses and splines.

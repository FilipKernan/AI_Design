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
- **Never a guess:** clashing constraints are named, and loose points are listed. `face()` refuses both.
- **No flips:** a solve starts from the last good shape. If one jump fails, it walks there in steps.
  An answer that is mirrored, or whose outline or holes cross, is refused.
- **In a design:** `d.sketch("plate", s, lambda p: {"width": p.width})` reports D070 to D072.
- **Big first jumps:** solve a size close to your rough sketch first, then change it.

Not yet: ellipses and splines.

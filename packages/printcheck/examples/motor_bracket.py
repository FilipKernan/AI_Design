"""NEMA 17 bracket, before and after fixing what printcheck reports."""
from build123d import Align, Axis, Box, Cylinder, GridLocations, Pos, Rot, chamfer

from printcheck import check

UP = (Align.CENTER, Align.CENTER, Align.MIN)


def bracket(rib=0.6, gusset=False):
    """rib: side rib thickness in mm. gusset: support the shelf with a 45 degree slope."""
    part = Box(60, 50, 5, align=UP) + Pos(0, 22.5, 0) * Box(60, 5, 50, align=UP)  # base and motor plate
    part -= Pos(0, -4, 0) * (GridLocations(44, 28, 2, 2) * Cylinder(2.2, 20))
    face = Pos(0, 22.5, 27) * Rot(90, 0, 0)
    part -= face * Cylinder(11.5, 20)  # motor boss
    part -= face * (GridLocations(31, 31, 2, 2) * Cylinder(1.7, 20))  # NEMA 17 bolts, 31 mm apart
    for x in (-29, 29):
        part += Pos(x, 0, 5) * Box(rib, 40, 20, align=UP)
    shelf = Pos(0, 15, 45) * Box(60, 10, 5, align=UP)
    part += shelf
    if gusset:
        block = Pos(0, 15, 35) * Box(60, 10, 10, align=UP)
        part += chamfer(block.edges().filter_by(Axis.X).group_by(Axis.Z)[0].sort_by(Axis.Y)[0], 9.99)
    return part


if __name__ == "__main__":
    for title, part in (("First draft", bracket()), ("After fixes", bracket(rib=2.0, gusset=True))):
        print(f"--- {title}")
        for printer in ("bambu_p1p", "prusa_mk3"):
            print(check(part, printer, "petg"))

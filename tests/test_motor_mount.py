from dataclasses import replace

import pytest

from parts.motor_mount import MountParams, build

BASE = MountParams.load("config/motor_mount.yaml")


def _check(p):
    part, holes = build(p)
    assert part.is_valid and len(part.solids()) == 1
    box = part.bounding_box()
    assert abs(box.min.Z) < 1e-6 and box.size.Z == pytest.approx(p.plate + p.base_depth)
    assert max(box.size.X, box.size.Y) < 210
    round_faces = [f for f in part.faces() if f.geom_type.name == "CYLINDER"]
    vertical = [f for f in round_faces if f.bounding_box().size.Z == pytest.approx(p.plate, abs=0.01)]
    screws = [f for f in vertical if 2 * f.radius == pytest.approx(holes["motor_screw"].drawn, abs=1e-3)]
    assert len(screws) == 4 and len(round_faces) == 7
    xs = sorted({round(f.bounding_box().center().X, 3) for f in screws})
    ys = sorted({round(f.bounding_box().center().Y, 3) for f in screws})
    assert xs[1] - xs[0] == pytest.approx(p.motor_bolts, abs=0.01)
    assert ys[1] - ys[0] == pytest.approx(p.motor_bolts, abs=0.01)
    return part


def test_default_mount():
    _check(BASE)


@pytest.mark.parametrize("change", [
    dict(plate=4.0, base_depth=40.0),
    dict(plate=8.0, rib=6.0),
    dict(motor_face=56.4, motor_bolts=47.1, motor_pilot=38.1, motor_screw=5.0),  # NEMA 23
])
def test_changing_dimensions_still_passes(change):
    _check(replace(BASE, **change))


@pytest.mark.parametrize("change", [dict(motor_pilot=40.0), dict(base_bolts=44.0), dict(base_depth=6.0), dict(motor_bolts=38.0)])
def test_impossible_dimensions_are_refused(change):
    with pytest.raises(ValueError):
        build(replace(BASE, **change))


def test_mount_builds_after_a_flat_only_first_coupon():
    cal = {"printer": "p1p", "filament": "petg", "features": [
        dict(direction="flat", kind="hole", size=s, error=0.1, spread=0.03, repeats=3) for s in (3.0, 22.0)]}
    _, holes = build(BASE, cal)
    assert holes["motor_screw"].calibrated and holes["motor_screw"].drawn == pytest.approx(3.5)
    assert not holes["base_screw"].calibrated


def test_misspelled_parameter_is_refused(tmp_path):
    p = tmp_path / "m.yaml"
    p.write_text("plait: 5")
    with pytest.raises(ValueError, match="plait"):
        MountParams.load(p)

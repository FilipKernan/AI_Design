import csv
import math

import pytest
import trimesh

from fits.coupon import CouponConfig, Feature, build_coupons, load_config, write_coupons

CFG = load_config("config/coupon.yaml")


@pytest.mark.parametrize("printer", ["p1p", "mk3"])
def test_default_coupons_fit_both_printers_and_are_solid(printer):
    layouts = build_coupons(CFG, printer)
    assert set(layouts) == {"holes_flat", "holes_upright", "pegs_flat"}
    for name, layout in layouts.items():
        kind = name.split("s_")[0]
        rows = layout.children
        assert len(rows) == sum(f.kind == kind for f in CFG.features)
        assert abs(layout.bounding_box().min.Z) < 1e-6
        for row in rows:
            assert row.is_valid and len(row.solids()) == 1, name


def _diameters(layout):
    """Diameters of the round faces, read back from the finished solid."""
    found = set()
    for face in layout.faces():
        if face.geom_type.name == "CYLINDER":
            found.add(round(2 * face.radius, 3))
    return found


@pytest.mark.parametrize("name,kind", [("holes_flat", "hole"), ("holes_upright", "hole"), ("pegs_flat", "peg")])
def test_drawn_sizes_are_exact(name, kind):
    want = {round(f.size + o, 3) for f in CFG.features if f.kind == kind for o in CFG.offsets}
    assert want <= _diameters(build_coupons(CFG, "p1p")[name])


def test_one_hole_removes_the_right_volume():
    def volume(offset):
        return build_coupons(CouponConfig((offset, 0.4), 8, (Feature("hole", 22),)), "p1p")["holes_flat"].volume
    # Same labels either way except the digit, so compare hole areas with a small allowance for text.
    got = volume(0.1) - volume(0.3)
    assert got == pytest.approx(math.pi / 4 * (22.3**2 - 22.1**2) * 8, abs=3)


def test_files_and_blank_sheet(tmp_path):
    cfg = CouponConfig((0.0, 0.1), 8, (Feature("hole", 10), Feature("peg", 10)))
    paths = write_coupons(cfg, "mk3", "petg", tmp_path)
    for p in paths:
        assert p.stat().st_size > 0
        if p.suffix == ".stl":
            assert trimesh.load(p).is_watertight
    rows = list(csv.DictReader(paths[-1].open()))
    assert len(rows) == 3 * 2 * 3  # holes flat, holes upright, pegs; 2 offsets; 3 repeats
    with pytest.raises(FileExistsError):
        write_coupons(cfg, "mk3", "petg", tmp_path)


def test_first_run_config_prints_flat_only():
    assert set(build_coupons(load_config("config/coupon_first.yaml"), "mk3")) == {"holes_flat", "pegs_flat"}


def test_slots_have_the_drawn_width():
    layouts = build_coupons(CouponConfig((0.0, 0.2), 5, (Feature("slot", 10),)), "p1p")
    assert set(layouts) == {"slots_flat", "slots_upright"}
    for layout in layouts.values():
        xs = sorted({round(f.center().X, 3) for f in layout.faces()
                     if abs(f.normal_at().X) > 0.99 and f.area > 40})
        assert xs[2] - xs[1] == pytest.approx(10.0, abs=1e-3)
        assert xs[4] - xs[3] == pytest.approx(10.2, abs=1e-3)


def test_too_big_for_the_bed_is_refused():
    with pytest.raises(ValueError, match="over the"):
        build_coupons(CouponConfig(tuple(i / 10 for i in range(12)), 8, (Feature("hole", 22),)), "p1p")


@pytest.mark.parametrize("text", [
    "offsets: [0]\nfeatures: [{kind: cone, size: 5}]",
    "offsets: [-6]\nfeatures: [{kind: hole, size: 5}]",
    "offsets: [0, 0]\nfeatures: [{kind: hole, size: 5}]",
    "offsets: [0]\nfeatures: []",
])
def test_bad_config_is_refused(tmp_path, text):
    path = tmp_path / "c.yaml"
    path.write_text(text)
    with pytest.raises(ValueError):
        load_config(path)


def test_a_refused_run_leaves_the_printed_files_alone(tmp_path):
    first = CouponConfig((0.0,), 8, (Feature("hole", 10),), ("flat",))
    paths = write_coupons(first, "mk3", "petg", tmp_path)
    before = {p: p.read_bytes() for p in paths}
    with pytest.raises(FileExistsError):
        write_coupons(CouponConfig((0.3,), 8, (Feature("hole", 10),), ("flat",)), "mk3", "petg", tmp_path)
    assert {p: p.read_bytes() for p in paths} == before

import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
import trimesh
from cadcore.report import Verdict

from printtune.cli import main
from printtune.gcode import read
from printtune.pancake import PancakeSlicer, Tops
from printtune.slicer import Settings
from printtune.tune import Tune, tune

MM3_PER_MM = np.pi * 1.75**2 / 4
DOMES = Path(__file__).parent / "domes"  # caps 60 mm across, rising 1.5 and 6 mm


def gcode(cm3):
    mm = cm3 * 1000 / MM3_PER_MM
    return (f"M83\n; FEATURE: Sparse infill\nG1 X1 E{mm:.6f}\n; filament_diameter = 1.75\n"
            f"; filament used [mm] = {mm:.2f}\n; filament used [cm3] = {cm3:.4f}\n")


def test_pancake_labels_are_read_too():
    assert read(gcode(2)).by_type["Sparse infill"] == pytest.approx(2, rel=1e-4)


class FakePancake:
    def __init__(self, rms=0.007, mm2=2700.0, hits=0, unreachable=False, extra=0.0):
        self.given = dict(rms_mm=rms, curved_mm2=mm2, hits=hits, unreachable=unreachable, checked=True)
        self.extra = extra

    def slice(self, mesh, settings):
        return gcode(6)

    def tops(self, mesh, settings, curved):
        if not curved:
            return Tops(gcode(6), rms_mm=0.057, curved_mm2=0, hits=0, unreachable=False, checked=False, seconds=1200)
        return Tops(gcode(6 * (1 + self.extra)), seconds=1300, **self.given)


def study(**change):
    given = {"mesh": trimesh.creation.box((30, 20, 10)), "printer": "bambu_p1p", "filament": "petg", "trials": 2,
             "patterns": ("grid",), "curved": True, **change}
    return Tune("cover", **given)


def test_curved_tops_are_used_when_they_score_better():
    result = tune(study(), FakePancake())
    assert result.best.top.curved and result.report.verdict == Verdict.PASS
    assert "0.057" in result.best.top.why and "0.007" in result.best.top.why
    found, = result.report.diagnostics
    assert found.code == "M007" and "experimental" in found.message and result.best.gcode


@pytest.mark.parametrize("slicer,why", [
    (FakePancake(mm2=0), "no top"), (FakePancake(hits=3), "hit"), (FakePancake(unreachable=True), "reach"),
    (FakePancake(rms=0.055), "not enough"), (FakePancake(extra=0.2), "more plastic"),
], ids=["nothing to curve", "head hits", "unreachable", "no better", "heavier"])
def test_otherwise_it_stays_flat_and_says_why(slicer, why):
    result = tune(study(), slicer)
    assert not result.best.top.curved and why in result.best.top.why
    assert "M006" in [d.code for d in result.report.diagnostics] and result.report.verdict == Verdict.PASS


def test_a_clearance_that_was_never_checked_is_not_trusted():
    slicer = FakePancake()
    slicer.given["checked"] = False
    assert not tune(study(), slicer).best.top.curved


def test_curved_layers_are_only_for_the_p1p():
    with pytest.raises(ValueError, match="P1P"):
        study(printer="prusa_mk3")


def test_the_command_line_writes_the_gcode_to_print(tmp_path, monkeypatch):
    monkeypatch.setattr("printtune.cli.PancakeSlicer", lambda **_: FakePancake())
    part = tmp_path / "cover.py"
    part.write_text("import trimesh\nfrom printtune.tune import Tune\n"
                    "s = Tune('cover', mesh=trimesh.creation.box((30, 20, 10)), curved=True, trials=2)\n")
    assert main([str(part), "-o", str(tmp_path / "out")]) == 0
    assert (tmp_path / "out" / "cover.gcode").read_text().startswith("M83")
    assert json.loads((tmp_path / "out" / "cover.settings.json").read_text())["top"]["curved"] is True


@pytest.fixture(scope="module")
def pancake():
    slicer = PancakeSlicer("bambu_p1p", "petg")
    if not slicer.available():
        pytest.skip("PancakeSlicer's image isn't on this machine")
    return slicer


def on_the_bed(name):
    mesh = trimesh.load(DOMES / name)
    mesh.apply_translation((128, 128, 0))
    return mesh


def test_pancake_follows_a_gentle_dome_and_refuses_a_steep_one(pancake):
    settings = Settings("grid", 15, 2)
    mesh = on_the_bed("dome1.5.stl")
    flat, curved = pancake.tops(mesh, settings, False), pancake.tops(mesh, settings, True)
    assert curved.curved_mm2 > 1000 and curved.hits == 0 and curved.checked and curved.rms_mm < 0.5 * flat.rms_mm
    for sliced in (flat, curved):
        use = read(sliced.gcode)
        assert use.total == pytest.approx(use.claimed, rel=0.02)
    steep = pancake.tops(on_the_bed("dome6.stl"), settings, True)
    assert steep.unreachable or steep.curved_mm2 == 0


def test_a_whole_study_curves_a_gentle_cover(pancake):
    result = tune(study(mesh=on_the_bed("dome1.5.stl"), trials=2), pancake)
    assert result.best.top.curved, result.best.top.why


def test_a_machine_command_with_a_bare_axis_letter_is_not_a_number():
    assert read("M17 E Z\nG28 E\n" + gcode(2)).total == pytest.approx(2, rel=1e-4)


def test_the_start_codes_load_line_is_not_counted_against_the_part():
    """Orca's total includes the line it draws along the bed before the part; its flushes in place it leaves out."""
    part = 100.0  # mm of filament, too little for a total rounded to 0.01 cm3 to agree within 2%
    text = ("M83\n; FEATURE: Custom\nG1 E50 F200\nG0 X240 E15 F4800\nG0 Y11 E0.7\nG0 E0.2\n"
            f"; FEATURE: Sparse infill\nG1 X1 E{part}\n; filament_diameter = 1.75\n"
            f"; filament used [mm] = {part + 15.7:.2f}\n; filament used [cm3] = {0.28:.2f}\n")
    use = read(text)
    assert use.total == pytest.approx(use.claimed, rel=1e-4) == pytest.approx(part * MM3_PER_MM / 1000, rel=1e-4)


def run_recorded(monkeypatch, curved):
    """What the engine is asked to do, without running it."""
    seen = {}

    def run(args, **_):
        seen["args"] = args
        out, report = (args[args.index(flag) + 1] for flag in ("-o", "--json"))
        folder = Path(next(a for a in args if a.endswith(":/work")).removesuffix(":/work"))
        (folder / Path(out).name).write_text(gcode(1))
        (folder / Path(report).name).write_text('{"totals": {}}')
        return type("Done", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    slicer = PancakeSlicer("bambu_p1p", "petg", command=None)
    slicer.command = None
    monkeypatch.setattr(PancakeSlicer, "available", lambda self: True)
    monkeypatch.setattr("printtune.pancake.subprocess.run", run)
    slicer.tops(trimesh.creation.box((20, 20, 10)), Settings("grid", 15, 2), curved)
    return seen["args"]


@pytest.mark.parametrize("curved", [False, True])
def test_overhangs_get_support(monkeypatch, curved):
    args = run_recorded(monkeypatch, curved)
    assert "enable_support=1" in args and "support_threshold_angle=45" in args


def test_the_container_sees_the_files_at_a_path_any_system_can_mount(monkeypatch):
    args = run_recorded(monkeypatch, False)
    assert args[-1] == "/work/part.stl" and args[args.index("-o") + 1] == "/work/part.gcode"


@pytest.mark.parametrize("missing", ["flat", "curved"])
def test_a_top_error_it_did_not_measure_keeps_it_flat(missing):
    class Unmeasured(FakePancake):
        def tops(self, mesh, settings, curved):
            found = super().tops(mesh, settings, curved)
            return replace(found, rms_mm=None) if curved == (missing == "curved") else found

    result = tune(study(), Unmeasured())
    assert not result.best.top.curved and "measure" in result.best.top.why and result.best.gcode
    assert result.report.verdict == Verdict.PASS


def test_pancake_supports_a_bar_in_mid_air(pancake):
    bar = trimesh.boolean.union([trimesh.creation.box((10, 10, 30), trimesh.transformations.translation_matrix((0, 0, 15))),
                                 trimesh.creation.box((60, 10, 5), trimesh.transformations.translation_matrix((0, 0, 32)))])
    bar.apply_translation((128, 128, 0))
    flat, curved = (pancake.tops(bar, Settings("grid", 15, 2), c) for c in (False, True))
    assert "Support" in read(flat.gcode).by_type
    # The engine's curved mode lays none, whatever it is told, so such a part has to stay flat.
    assert "Support" not in read(curved.gcode).by_type
    result = tune(study(mesh=bar, trials=1), pancake)
    assert not result.best.top.curved and "Support" in read(result.best.gcode).by_type, result.best.top.why


def test_a_curved_slice_that_drops_support_is_not_used():
    class Unsupported(FakePancake):
        def tops(self, mesh, settings, curved):
            found = super().tops(mesh, settings, curved)
            if curved:
                return found
            return replace(found, gcode=found.gcode.replace("G1 X1 E", "; FEATURE: Support\nG1 X1 E100\n"
                                                            "; FEATURE: Sparse infill\nG1 X1 E"))

    result = tune(study(), Unsupported())
    assert not result.best.top.curved and "support" in result.best.top.why


@pytest.mark.parametrize("size", [(10, 10, 2), (20, 20, 10)])
def test_a_small_parts_plastic_adds_up(pancake, size):
    mesh = trimesh.creation.box(size, trimesh.transformations.translation_matrix((128, 128, size[2] / 2)))
    use = read(pancake.slice(mesh, Settings("grid", 15, 2)))
    assert use.total == pytest.approx(use.claimed, rel=0.02)

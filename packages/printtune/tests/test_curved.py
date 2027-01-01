import json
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

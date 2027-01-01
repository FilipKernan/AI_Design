import json

import pytest
import trimesh
from build123d import Box
from cadcore.report import Verdict
from printcheck.slicer import find_slicer

from printtune.cli import main
from printtune.gcode import read
from printtune.slicer import PrusaSlicer, Settings
from printtune.tune import Tune, tune

# 10 mm of filament as perimeter, a retraction and its undoing, 5 mm as infill; absolute E with a reset.
ABSOLUTE = """M82
G92 E0
;TYPE:External perimeter
G1 X10 E4
G1 X20 E10
G1 E8 F2400
G1 X30
G1 E10
;TYPE:Internal infill
G1 X40 E12
G92 E0
G3 X50 Y1 I1 J0 E3
; filament_diameter = 1.75
; filament used [mm] = 15.00
; filament used [cm3] = 0.04
"""
MM3_PER_MM = 3.14159265 * 1.75**2 / 4


def relative(text):
    return ("M83\n;TYPE:External perimeter\nG1 X10 E4\nG1 X20 E6\nG1 E-2\nG1 E2\n;TYPE:Internal infill\n"
            "G1 X40 E2\nG3 X50 Y1 I1 J0 E3\n" + text[text.index("; filament_diameter"):])


@pytest.mark.parametrize("text", [ABSOLUTE, relative(ABSOLUTE)], ids=["absolute", "relative"])
def test_gcode_volume_is_split_by_what_it_is_for(text):
    use = read(text)
    assert use.by_type["External perimeter"] == pytest.approx(10 * MM3_PER_MM / 1000)
    assert use.by_type["Internal infill"] == pytest.approx(5 * MM3_PER_MM / 1000)
    assert use.total == pytest.approx(15 * MM3_PER_MM / 1000)
    assert use.claimed == pytest.approx(0.04)


def test_gcode_without_the_slicers_own_total_is_refused():
    with pytest.raises(ValueError, match="total"):
        read("G1 X1 E1\n")


class FakeSlicer:
    """Costs what a slicer would, roughly: more walls and infill use more, gyroid least, turned parts need support."""

    def __init__(self, claimed=1.0, broken=()):
        self.claimed, self.broken, self.calls = claimed, broken, []

    def slice(self, mesh, settings: Settings) -> str:
        self.calls.append(settings)
        if settings.pattern in self.broken:
            raise RuntimeError("PrusaSlicer failed: no")
        grams = (settings.walls + settings.density / 20 + (0 if settings.pattern == "gyroid" else 0.5)) * mesh.volume / 6000
        support = 0 if mesh.extents[2] <= 10.01 else 3
        mm = (grams + support) * 1000 / MM3_PER_MM
        return (f"M83\n;TYPE:Internal infill\nG1 X1 E{mm:.6f}\n; filament_diameter = 1.75\n"
                f"; filament used [mm] = {mm:.2f}\n; filament used [cm3] = {(grams + support) * self.claimed:.4f}\n")


def study(**change):
    given = {"mesh": trimesh.creation.box((30, 20, 10)), "printer": "bambu_p1p", "filament": "petg",
             "densities": (15, 45), "walls": (2, 4), "patterns": ("grid", "gyroid"), "trials": 40, **change}
    return Tune("plate", **given)


def test_it_picks_the_lightest_settings_in_the_ranges():
    result = tune(study(), FakeSlicer())
    assert result.report.verdict == Verdict.PASS, str(result.report)
    best = result.best
    assert (best.settings.density, best.settings.walls, best.settings.pattern) == (15, 2, "gyroid")
    assert best.mesh.extents[2] == pytest.approx(10)
    assert best.grams == pytest.approx(2.75 * 1.27, rel=1e-3)  # PETG is 1.27 g/cm3


def test_a_way_up_that_puts_layers_across_the_load_is_not_tried():
    result = tune(study(load_axis="z"), FakeSlicer())  # the part's z must not point up off the bed
    assert result.best.mesh.extents[2] != pytest.approx(10)
    assert abs((result.best.matrix[:3, :3] @ [0, 0, 1])[2]) < 0.5


def test_it_tunes_the_parts_own_parameters_within_what_is_accepted():
    result = tune(study(mesh=None, part=lambda t: trimesh.creation.box((30, 20, t)), params={"t": (2, 10)},
                        accept=lambda mesh, params: params["t"] >= 5, densities=(20, 20), walls=(2, 2),
                        patterns=("gyroid",)), FakeSlicer())
    assert result.best.params["t"] == pytest.approx(5, abs=1.0) and result.best.params["t"] >= 5


def test_when_nothing_is_acceptable_it_fails():
    result = tune(study(accept=lambda mesh, params: False, trials=5), FakeSlicer())
    assert result.report.verdict == Verdict.FAIL and result.best is None
    assert [d.code for d in result.report.diagnostics] == ["M001"]


def test_a_total_that_disagrees_with_the_slicers_is_unknown():
    result = tune(study(trials=4), FakeSlicer(claimed=1.05))
    assert result.report.verdict == Verdict.UNKNOWN and "M002" in [d.code for d in result.report.diagnostics]


def test_a_slicer_that_fails_for_some_settings_is_said():
    result = tune(study(), FakeSlicer(broken=("gyroid",)))
    assert result.best.settings.pattern == "grid"
    assert "M003" in [d.code for d in result.report.diagnostics]
    nothing = tune(study(trials=4), FakeSlicer(broken=("grid", "gyroid")))
    assert nothing.report.verdict == Verdict.UNKNOWN and nothing.best is None


@pytest.mark.parametrize("change,says", [
    ({"densities": (45, 15)}, "densities"), ({"densities": (0, 120)}, "densities"), ({"walls": (0, 2)}, "walls"),
    ({"patterns": ()}, "patterns"), ({"patterns": ("swirl",)}, "swirl"), ({"trials": 0}, "trials"),
    ({"load_axis": "up"}, "load_axis"), ({"mesh": None}, "mesh"), ({"params": {"t": (2, 1)}, "part": Box}, "t"),
    ({"printer": "nope"}, "nope"),
])
def test_bad_input_is_refused(change, says):
    with pytest.raises(ValueError, match=says):
        study(**change)


def test_command_line_writes_the_part_and_its_settings_only_when_it_passes(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("printtune.cli.PrusaSlicer", lambda **_: FakeSlicer())
    text = ("import trimesh\nfrom printtune.tune import Tune\n"
            "s = Tune('{name}', mesh=trimesh.creation.box((30, 20, 10)), printer='bambu_p1p', filament='petg',\n"
            "         trials=6{more})\n")
    good, bad, out = tmp_path / "good.py", tmp_path / "bad.py", tmp_path / "out"
    good.write_text(text.format(name="ok", more=""))
    bad.write_text(text.format(name="no", more=", accept=lambda mesh, params: False"))
    assert main([str(good), "-o", str(out), "--json"]) == 0
    assert (out / "ok.stl").exists() and "density" in json.loads((out / "ok.settings.json").read_text())
    assert json.loads(capsys.readouterr().out)[0]["verdict"] == "pass"
    assert main([str(bad), "-o", str(out)]) == 1 and not (out / "no.stl").exists()
    assert main([str(tmp_path / "none.py")]) == 2


def test_prusaslicer_totals_agree_within_two_percent():
    try:
        find_slicer()
    except RuntimeError:
        pytest.skip("PrusaSlicer not installed")
    mesh = trimesh.creation.box((30, 30, 30))
    for pattern in ("gyroid", "grid", "cubic", "honeycomb"):
        use = read(PrusaSlicer(printer="prusa_mk3", filament="petg").slice(mesh, Settings(pattern, 15, 2)))
        assert use.total == pytest.approx(use.claimed, rel=0.02), pattern
        assert use.by_type["Internal infill"] > 0

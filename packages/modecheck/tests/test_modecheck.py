import asyncio
import json
import math
import shutil

import numpy as np
import pytest
import trimesh
from cadcore.report import Verdict

from modecheck.cli import main
from modecheck.mcp_server import server
from modecheck.modes import Box, Mass, Motor, Study, analyze

tools = pytest.mark.skipif(not (shutil.which("gmsh") and shutil.which("ccx")), reason="needs Gmsh and CalculiX")

LENGTH, WIDTH, THICK = 100.0, 10.0, 5.0
E, DENSITY = 2117.0, 1.27e-9  # MPa and t/mm3


def bar():
    return trimesh.creation.box(bounds=[(0, 0, 0), (LENGTH, WIDTH, THICK)])


ROOT = Box((-1, -1, -1), (0.01, WIDTH + 1, THICK + 1))


def study(**change):
    return Study(**{"name": "bar", "part": bar(), "held": [ROOT], "size": 3.0, **change})


class Fake:
    """A solver whose answers are given: one list of frequencies for the coarse mesh, one for the fine."""

    def __init__(self, coarse=(100.0, 210.0, 650.0), fine=None, elements=(1000, 3000)):
        self.coarse, self.fine, self.asked = list(coarse), list(fine or coarse), []
        self.elements = elements

    def frequencies(self, study, size, modes):
        self.asked.append((size, modes))
        coarse = size == study.size
        return (self.coarse if coarse else self.fine)[:modes], self.elements[0 if coarse else 1]


def codes(result):
    return [d.code for d in result.report.diagnostics]


def motor(rpm, **change):
    return Motor("wheel", rpm=rpm, **change)


def test_a_motor_well_away_from_every_mode_passes():
    result = analyze(study(motors=[motor(1500)]), Fake())  # 25 and 50 Hz
    assert result.report.verdict == Verdict.PASS and codes(result) == []
    assert result.frequencies[:2] == (100.0, 210.0)
    assert "100" in result.report.checks[-1].name


@pytest.mark.parametrize("rpm,harmonic", [(6000, 1), (3000, 2), (5400, 1)])
def test_a_motor_near_a_mode_fails_and_says_which(rpm, harmonic):
    result = analyze(study(motors=[motor(rpm)]), Fake())
    found = result.report.diagnostics[0]
    assert result.report.verdict == Verdict.FAIL and found.code == "V001"
    assert "wheel" in found.message and "100" in found.message and f"{rpm * harmonic / 60:g} Hz" in found.message


def test_a_mesh_still_changing_is_unknown():
    result = analyze(study(motors=[motor(600)]), Fake(coarse=[130, 240, 700], fine=[100, 210, 650]))
    assert result.report.verdict == Verdict.UNKNOWN and "V002" in codes(result)


def test_more_modes_are_asked_for_until_they_pass_the_fastest_motor_or_it_is_unknown():
    fake = Fake(coarse=[10.0 * i for i in range(1, 100)])
    assert analyze(study(motors=[motor(6000, harmonics=(1,))], modes=3, margin=0.01), fake).frequencies[-1] > 101
    stuck = analyze(study(motors=[motor(60000)]), Fake())
    assert "V003" in codes(stuck) and stuck.report.verdict == Verdict.UNKNOWN


def test_a_solver_that_fails_is_unknown_and_says_how_to_fix_it():
    class Broken:
        def frequencies(self, *_):
            raise RuntimeError("ccx not found")

    result = analyze(study(), Broken())
    found, = result.report.diagnostics
    assert found.code == "V004" and result.report.verdict == Verdict.UNKNOWN and found.fix
    assert result.frequencies == ()


@pytest.mark.parametrize("change", [{"held": []}, {"size": 0}, {"margin": 1}, {"modes": 0}, {"poisson": 0.5},
                                    {"name": "a/b"}, {"filament": "pla"}, {"modulus": -1}])
def test_a_study_that_makes_no_sense_is_refused(change):
    with pytest.raises(ValueError):
        study(**change)


@pytest.mark.parametrize("make", [lambda: Motor("m", rpm=0), lambda: Motor("m", rpm=100, harmonics=()),
                                  lambda: Mass(0, ROOT), lambda: Box((1, 0, 0), (0, 1, 1))])
def test_bad_motors_masses_and_boxes_are_refused(make):
    with pytest.raises(ValueError):
        make()


def cantilever(mode_thickness, mass_g=0.0):
    """Euler-Bernoulli first frequency of the bar held at one end, with an optional mass at the tip."""
    inertia = (WIDTH if mode_thickness == THICK else THICK) * mode_thickness**3 / 12
    beam = DENSITY * WIDTH * THICK * LENGTH
    if not mass_g:
        return 1.875104**2 / (2 * math.pi * LENGTH**2) * math.sqrt(E * inertia / (DENSITY * WIDTH * THICK))
    return math.sqrt(3 * E * inertia / (LENGTH**3 * (mass_g * 1e-6 + 0.2427 * beam))) / (2 * math.pi)


@tools
def test_a_cantilever_matches_beam_theory():
    result = analyze(study())
    assert result.frequencies[0] == pytest.approx(cantilever(THICK), rel=0.02)
    assert result.frequencies[1] == pytest.approx(cantilever(WIDTH), rel=0.03)


@tools
def test_a_mass_at_the_tip_lowers_the_frequency_as_theory_says():
    tip = Mass(20, Box((LENGTH - 6, -1, -1), (LENGTH + 1, WIDTH + 1, THICK + 1)))
    result = analyze(study(masses=[tip]))
    # The mass sits a little inside the end, so the real bar rings a little higher than a point at the tip.
    assert result.frequencies[0] == pytest.approx(cantilever(THICK, 20), rel=0.08)


@tools
@pytest.mark.parametrize("change,why", [({"held": [Box((500, 0, 0), (501, 1, 1))]}, "held"),
                                        ({"held": [Box((0, 0, 0), (0.01, 0.01, 0.01))]}, "held"),
                                        ({"masses": [Mass(5, Box((500, 0, 0), (501, 1, 1)))]}, "mass")])
def test_a_region_that_misses_the_part_is_unknown(change, why):
    result = analyze(study(**change))
    assert result.report.verdict == Verdict.UNKNOWN and why in result.report.diagnostics[0].message


SOURCE = """import trimesh
from modecheck.modes import Box, Motor, Study
s = Study('bar', part=trimesh.creation.box(bounds=[(0, 0, 0), (100, 10, 5)]), size=3.0,
          held=[Box((-1, -1, -1), (0.01, 11, 6))], motors=[Motor('wheel', rpm={rpm})])
"""


@tools
@pytest.mark.parametrize("rpm,code", [(1200, 0), (6300, 1)])
def test_the_command_line_and_mcp_give_the_same_verdict(tmp_path, capsys, rpm, code):
    f = tmp_path / "bar.py"
    f.write_text(SOURCE.format(rpm=rpm))
    assert main([str(f), "--json"]) == code
    from_cli, = json.loads(capsys.readouterr().out)
    stl = tmp_path / "bar.stl"
    bar().export(stl)
    reply = asyncio.run(server.call_tool("check_vibration", {
        "part_path": str(stl), "held": [[[-1, -1, -1], [0.01, 11, 6]]], "size": 3.0,
        "motors": [{"name": "wheel", "rpm": rpm}]}))
    from_mcp = json.loads(reply.content[0].text)
    assert from_mcp["verdict"] == from_cli["verdict"]
    assert [d["code"] for d in from_mcp["diagnostics"]] == [d["code"] for d in from_cli["diagnostics"]]
    assert from_mcp["frequencies_hz"][0] == pytest.approx(cantilever(THICK), rel=0.02)


def test_the_command_line_says_unknown_for_a_file_with_no_study(tmp_path, capsys):
    f = tmp_path / "empty.py"
    f.write_text("x = 1\n")
    assert main([str(f)]) == 2 and "V000" in capsys.readouterr().out


def test_two_meshes_that_are_much_the_same_prove_nothing():
    result = analyze(study(motors=[motor(1500)]), Fake(elements=(22, 22)))
    assert result.report.verdict == Verdict.UNKNOWN and "V002" in codes(result)


def test_with_no_motor_there_is_nothing_to_check_against():
    result = analyze(study(), Fake())
    assert result.report.verdict == Verdict.UNKNOWN and codes(result) == ["V005"] and result.frequencies


@pytest.mark.parametrize("change", [{"held": [((0, 0, 0), (1, 1, 1))]}, {"motors": [3000]}, {"masses": [5]}])
def test_plain_tuples_and_numbers_are_refused_by_name(change):
    with pytest.raises(ValueError, match="Box|Motor|Mass"):
        study(**change)


def test_any_error_from_the_solver_is_unknown():
    class Odd:
        def frequencies(self, *_):
            raise KeyError("corrupt")

    assert codes(analyze(study(motors=[motor(1500)]), Odd())) == ["V004"]


@tools
def test_a_size_too_big_for_the_part_is_brought_down_so_resonance_is_not_missed():
    result = analyze(study(size=100.0, motors=[motor(5400, harmonics=(1,))]))  # 90 Hz against a mode at 105
    assert result.frequencies[0] == pytest.approx(cantilever(THICK), rel=0.03)
    assert analyze(study(size=100.0, motors=[motor(6300, harmonics=(1,))])).report.verdict == Verdict.FAIL


@tools
@pytest.mark.parametrize("mesh,held", [
    (trimesh.creation.cylinder(5, 40), Box((-6, -6, -21), (6, 6, -19.9))),
    (trimesh.creation.icosphere(3, 10), Box((-11, -11, -11), (11, 11, -8)))], ids=["cylinder", "sphere"])
def test_curved_mesh_files_can_be_solved(tmp_path, mesh, held):
    mesh.export(tmp_path / "part.stl")
    result = analyze(study(part=str(tmp_path / "part.stl"), held=[held], motors=[motor(600)]))
    assert result.frequencies and "V004" not in codes(result)

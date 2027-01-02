import json
import shutil
import subprocess

import pytest
import yaml
from cadcore.joint import RotatingJoint
from cadcore.report import Verdict
from harnesscheck import Connector, Fuse, Harness, Load, Supply, Wire, ampacity, check, resistance, to_wireviz
from harnesscheck import spice
from harnesscheck.cli import main

NGSPICE = shutil.which("ngspice")


def harness(awg=20, length=200, current=1.0, peak=2.0, rating=3, voltage=(9.0, 12.6), **wire):
    return Harness(
        "bot",
        devices=[Supply("battery", voltage=11.1, max_current=10), Fuse("f1", rating=rating),
                 Load("motor", current=current, peak=peak, voltage=voltage)],
        wires=[Wire("feed", "battery.+", "f1.in", awg=20, length=20),
               Wire("red", "f1.out", "motor.+", awg=awg, length=length, **wire),
               Wire("black", "motor.-", "battery.-", awg=awg, length=length, **wire)])


def codes(report, severity=None):
    return sorted({d.code for d in report.diagnostics if severity is None or d.severity.value == severity})


def errors(h, **options):
    return codes(check(h, spice_check=False, **options), "error")


def test_copper_resistance_matches_the_wire_tables():
    # AWG 20 annealed copper at 20 C: 33.3 ohm/km; AWG 24: 84.2 ohm/km
    assert resistance(20, 1000, 20) == pytest.approx(0.0333, rel=0.005)
    assert resistance(24, 1000, 20) == pytest.approx(0.0842, rel=0.005)
    assert resistance(20, 1000, 70) > resistance(20, 1000, 20)


def test_ampacity_is_the_ecss_table_derated_by_temperature_rise_and_bundle():
    assert ampacity(20, rise=80) == pytest.approx(7.7)
    assert ampacity(20, rise=200) == pytest.approx(7.7)  # never above the table
    assert ampacity(20, rise=20) == pytest.approx(7.7 / 2)
    assert ampacity(20, rise=80, wires=3) == pytest.approx(7.7 * 0.81)
    assert ampacity(20, rise=80, wires=12) == pytest.approx(7.7 * 0.49)  # next row up in the table
    assert ampacity(10, rise=80) is None
    assert ampacity(20, rise=80, wires=301) is None


def test_a_good_harness_passes():
    report = check(harness(), spice_check=False)
    assert report.ok, str(report)


@pytest.mark.parametrize("awg,current", [(28, 2.5), (24, 4), (20, 8)])
def test_too_much_current_for_the_wire(awg, current):
    assert "W020" in errors(harness(awg=awg, current=current, peak=current, rating=9))


def test_a_gauge_outside_the_table_is_unknown():
    report = check(harness(awg=10), spice_check=False)
    assert report.verdict == Verdict.UNKNOWN and "W021" in codes(report)


@pytest.mark.parametrize("length", [3000, 6000])
def test_voltage_drop_starves_the_load(length):
    assert "W010" in errors(harness(awg=28, length=length, current=0.5, peak=1.5, voltage=(11, 12.6), rating=1))


def test_supply_voltage_too_high_for_the_load():
    assert "W011" in errors(harness(voltage=(4.5, 6)))


def test_supply_can_not_deliver_the_peak():
    assert "W012" in errors(harness(current=2, peak=12, rating=3))


def test_a_load_with_no_return_wire():
    h = harness()
    assert "W001" in errors(Harness("bot", h.devices, h.wires[:2]))


def test_a_wire_across_the_supply_is_a_short():
    h = harness()
    assert "W002" in errors(Harness("bot", h.devices, [*h.wires, Wire("oops", "f1.out", "battery.-", awg=20, length=5)]))


def test_fuses():
    assert "W030" in errors(harness(current=2, peak=2, rating=1))  # blows in normal use
    assert "W031" in errors(harness(awg=28, rating=5))             # wire burns first
    h = harness()
    bypass = Wire("bypass", "battery.+", "motor.+", awg=20, length=5)
    assert "W033" in errors(Harness("bot", h.devices, [*h.wires, bypass]))


def test_a_thin_unfused_wire_is_warned_about():
    h = harness()
    thin = Harness("bot", h.devices, [Wire("feed", "battery.+", "f1.in", awg=28, length=20), *h.wires[1:]])
    assert "W032" in codes(check(thin, spice_check=False), "warning")


def test_connector_rating():
    h = Harness("bot", [Supply("battery", 11.1, 10), Connector("x1", pins=("1",), rating=1),
                        Load("motor", current=2, voltage=(9, 12.6))],
                [Wire("a", "battery.+", "x1.1", awg=20, length=50), Wire("b", "x1.1", "motor.+", awg=20, length=50),
                 Wire("c", "motor.-", "battery.-", awg=20, length=100)])
    assert "W022" in errors(h)


ELBOW = RotatingJoint("elbow", "base", "arm", axis=(0, 0, 1), limits=(-90, 90))
ACROSS = (("base", (-20, 0, 0)), ("base", (0, 10, 0)), ("arm", (20, 0, 0)))


def routed(length, **wire):
    wire = {"od": 1.8, "bend_radius": 20, **wire}
    return harness(length=length, path=ACROSS, **wire).with_joints([ELBOW])


def test_a_wire_across_a_joint_must_reach_in_every_pose():
    # 22.4 mm to the elbow point, then 22.4 mm to the arm point at 0 degrees and 30 mm at -90
    assert not errors(routed(60))
    assert "W050" in errors(routed(50))


def test_bend_radius_at_a_moving_joint():
    assert "W052" in errors(routed(60, bend_radius=10))
    report = check(routed(60, bend_radius=None), spice_check=False)
    assert report.verdict == Verdict.UNKNOWN and "W053" in codes(report)


def test_bad_input_is_refused():
    with pytest.raises(ValueError):
        Wire("w", "a.+", "b.+", awg=20, length=0)
    with pytest.raises(ValueError):
        Load("m", current=2, peak=1, voltage=(1, 2))
    h = harness()
    with pytest.raises(ValueError, match="motor"):
        Harness("bot", h.devices, [Wire("w", "motor.z", "battery.-", awg=20, length=5)])
    with pytest.raises(ValueError, match="twice|share"):
        Harness("bot", h.devices, [h.wires[0], h.wires[0]])
    with pytest.raises(ValueError, match="link"):
        harness(path=(("nowhere", (0, 0, 0)), ("base", (1, 0, 0)))).with_joints([ELBOW])


@pytest.mark.skipif(not NGSPICE, reason="ngspice not installed")
@pytest.mark.parametrize("awg,length,current", [(28, 3000, 0.5), (20, 200, 3), (14, 50, 10)])
def test_ngspice_agrees_with_our_solver(awg, length, current):
    report = check(harness(awg=awg, length=length, current=current, peak=current, rating=15))
    (run,) = [c for c in report.checks if c.name == "ngspice"]
    assert run.verdict == Verdict.PASS, str(report)


@pytest.mark.skipif(not NGSPICE, reason="ngspice not installed")
def test_ngspice_disagreement_is_caught(monkeypatch):
    real = spice.netlist
    monkeypatch.setattr(spice, "netlist", lambda *a: real(*a).replace(" DC ", " DC 1"))  # wrong supply
    assert "W040" in codes(check(harness()), "error")


def test_without_ngspice_the_outside_check_is_unknown(monkeypatch):
    monkeypatch.setattr(spice.shutil, "which", lambda name: None)
    report = check(harness())
    assert report.verdict == Verdict.UNKNOWN and "W041" in codes(report)


def test_wireviz_export(tmp_path):
    doc = yaml.safe_load(to_wireviz(harness()))
    assert set(doc["connectors"]) == {"battery", "f1", "motor"}
    assert doc["cables"]["red"]["length"] == pytest.approx(0.2)  # WireViz counts metres
    assert len(doc["connections"]) == 3
    if shutil.which("wireviz"):
        (tmp_path / "bot.yml").write_text(to_wireviz(harness()), encoding="utf-8")
        subprocess.run(["wireviz", "-f", "gt", str(tmp_path / "bot.yml")], check=True, capture_output=True)


SCRIPT = """
from harnesscheck import *
h = Harness("bot", [Supply("battery", 11.1, 10), Load("motor", current=8, voltage=(9, 12.6))],
            [Wire("red", "battery.+", "motor.+", awg=24, length=100),
             Wire("black", "motor.-", "battery.-", awg=24, length=100)])
"""


def test_command_line_and_mcp_give_the_same_verdict(tmp_path, capsys):
    (tmp_path / "bot.py").write_text(SCRIPT)
    args = [str(tmp_path / "bot.py"), "--json", "--no-spice"]
    assert main([*args, "--wireviz", str(tmp_path / "out")]) == 1
    (printed,) = json.loads(capsys.readouterr().out)
    assert printed["verdict"] == "fail" and (tmp_path / "out" / "bot.yml").exists()
    mcp = pytest.importorskip("harnesscheck.mcp_server")
    assert mcp.check_wiring(str(tmp_path / "bot.py"), spice=False)[0]["verdict"] == "fail"


def test_command_line_refuses_bad_input_without_writing(tmp_path, capsys):
    (tmp_path / "bot.py").write_text("raise RuntimeError('boom')")
    assert main([str(tmp_path / "bot.py"), "--wireviz", str(tmp_path / "out")]) == 2
    assert "boom" in capsys.readouterr().out and not (tmp_path / "out").exists()


def two_batteries(awg):
    """The motor's current comes home through the other battery's ground and one bridging wire."""
    return Harness("bot", [Supply("a", 11.1, 20), Supply("b", 5, 5), Load("motor", current=8, voltage=(9, 12.6))],
                   [Wire("feed", "a.+", "motor.+", awg=14, length=100),
                    Wire("home", "motor.-", "b.-", awg=14, length=100),
                    Wire("bridge", "b.-", "a.-", awg=awg, length=2000)])


def test_two_supplies_sharing_a_ground_wire():
    report = check(two_batteries(28), spice_check=bool(NGSPICE))
    assert {"W010", "W020"} <= set(codes(report, "error")), str(report)
    assert "W040" not in codes(report)
    assert not errors(two_batteries(14))


def test_a_signal_wire_outside_the_table_carries_nothing_and_passes():
    h = harness()
    devices = [*h.devices, Load("board", current=0.2, voltage=(9, 12.6), signals=("pwm",))]
    servo = Load("servo", current=0.2, voltage=(9, 12.6), signals=("sig",))
    wires = [*h.wires, Wire("bp", "f1.out", "board.+", awg=20, length=50),
             Wire("bm", "board.-", "battery.-", awg=20, length=50),
             Wire("sp", "f1.out", "servo.+", awg=20, length=50),
             Wire("sm", "servo.-", "battery.-", awg=20, length=50),
             Wire("pwm", "board.pwm", "servo.sig", awg=30, length=50)]
    assert check(Harness("bot", [*devices, servo], wires), spice_check=False).ok


def test_a_load_wired_backwards():
    h = harness()
    swapped = [h.wires[0], Wire("red", "f1.out", "motor.-", awg=20, length=200),
               Wire("black", "motor.+", "battery.-", awg=20, length=200)]
    assert "W004" in errors(Harness("bot", h.devices, swapped))


@pytest.mark.parametrize("name", ["", "../up", "a/b", "a\\b"])
def test_a_harness_name_is_a_plain_file_name(name):
    with pytest.raises(ValueError):
        Harness(name, harness().devices, [])


# PR 22 review findings

def fed(*wires, fuses=(), loads=("m",), supplies=(("bat", 12),)):
    devices = [Supply(n, v, 20) for n, v in supplies] + [Fuse(n, r) for n, r in fuses]
    devices += [Load(n, current=0.5, voltage=(5, 13)) for n in loads]
    return Harness("bot", devices, [Wire(n, a, b, awg=g, length=100) for n, a, b, g in wires])


def test_f1_a_fuse_in_the_return_lead_guards_the_supply_wire_too():
    h = fed(("up", "bat.+", "m.+", 28), ("down", "m.-", "f.in", 20), ("home", "f.out", "bat.-", 20), fuses=[("f", 14)])
    assert "W031" in errors(h)


def test_f1_the_load_return_must_stand_the_fuse_in_the_supply_lead():
    h = fed(("feed", "bat.+", "f.in", 16), ("up", "f.out", "m.+", 16), ("down", "m.-", "bat.-", 28), fuses=[("f", 7)])
    assert [d.source for d in check(h, spice_check=False).diagnostics if d.code == "W031"] == ["down"]


def branches(trunk=16, thin=28):
    return fed(("feed", "bat.+", "main.in", 16), ("trunk", "main.out", "br.in", trunk),
               ("thin", "br.out", "m.+", thin), ("thin2", "m.-", "bat.-", thin), fuses=[("main", 7), ("br", 1)])


def test_f2_the_smallest_fuse_upstream_protects_a_wire():
    assert not errors(branches())
    assert "W031" in errors(branches(trunk=28))  # a short at br.in is stopped only by the main fuse


@pytest.mark.parametrize("awg", ["20", -4000, 20.5, True])
def test_f3_a_bad_gauge_is_refused_at_once(awg, tmp_path, capsys):
    with pytest.raises(ValueError, match="awg"):
        Wire("w", "a.+", "b.+", awg=awg, length=10)
    (tmp_path / "bot.py").write_text(SCRIPT.replace("awg=24", f"awg={awg!r}"))
    assert main([str(tmp_path / "bot.py"), "--no-spice"]) == 2


@pytest.mark.parametrize("name", ["red.1", "a--b", "m"])
def test_f4_names_wireviz_can_not_read_are_refused(name):
    h = harness()
    with pytest.raises(ValueError):
        Harness("bot", h.devices, [*h.wires, Wire("motor" if name == "m" else name, "battery.+", "f1.in", 20, 5)])


def test_f4_colour_names_become_wireviz_codes():
    doc = yaml.safe_load(to_wireviz(harness(colour="black")))
    assert doc["cables"]["red"]["colors"] == ["BK"]


def test_f5_supplies_in_series_are_unknown_not_unwired():
    h = fed(("up", "a.+", "m.+", 20), ("link", "a.-", "b.+", 20), ("down", "m.-", "b.-", 20),
            supplies=[("a", 6), ("b", 6)])
    report = check(h, spice_check=False)
    assert report.verdict == Verdict.UNKNOWN and codes(report, "error") == ["W005"], str(report)


def test_f6_an_empty_harness_is_refused():
    for devices, wires in (([], []), (harness().devices, [])):
        with pytest.raises(ValueError, match="no wires"):
            Harness("bot", devices, wires)


def test_f8_a_wire_without_a_path_on_a_moving_robot_is_mentioned():
    report = check(routed(60), spice_check=False)
    assert [d.source for d in report.diagnostics if d.code == "W054"] == ["feed"]
    assert report.ok
    assert "W054" not in codes(check(harness(), spice_check=False))


def packs(rating, awg=16, trunk=None):
    """Two batteries side by side, each with its own fuse, joined at the load or at a splice before a trunk."""
    join = "m.+" if trunk is None else "x.1"
    devices = [Supply("a", 12, 20), Supply("b", 12, 20), Fuse("f1", rating), Fuse("f2", rating),
               Load("m", current=0.5, voltage=(5, 13)), Connector("x", pins=("1",), rating=20)]
    wires = [("b1", "a.+", "f1.in", 16), ("b2", "b.+", "f2.in", 16), ("p1", "f1.out", join, awg),
             ("p2", "f2.out", join, awg), ("r1", "m.-", "a.-", 12), ("r2", "m.-", "b.-", 12),
             *([("trunk", "x.1", "m.+", trunk)] if trunk else [])]
    return Harness("bot", devices, [Wire(n, a, b, awg=g, length=100) for n, a, b, g in wires])


def test_f9_packs_in_parallel_do_not_go_around_each_others_fuse():
    assert not errors(packs(7))
    assert {d.source for d in check(packs(7, awg=28), spice_check=False).diagnostics
            if d.code == "W031"} == {"p1", "p2"}


def test_f9_a_wire_fed_through_both_fuses():
    assert not errors(packs(2, trunk=20))                 # stands both fuses together
    report = check(packs(3, trunk=20), spice_check=False)  # stands one, not both
    assert report.verdict == Verdict.UNKNOWN and codes(report, "error") == ["W034"], str(report)
    assert "W031" in errors(packs(7, trunk=24))           # not even one

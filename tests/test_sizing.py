import csv

import pytest
import yaml

from fits import FitError, drawn_size, learn, load_calibration
from fits.cli import main
from fits.coupon import COLUMNS


def _sheet(path, error=0.12, wobble=0.0, repeats=3, sizes=(5, 10, 22)):
    """A made-up printer whose holes come out small and pegs come out big by `error`."""
    with path.open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(COLUMNS)
        for kind in ("hole", "peg"):
            for size in sizes:
                for rep in range(1, repeats + 1):
                    for off in (0.0, 0.1, 0.2):
                        drawn = size + off
                        e = error + wobble * (rep - 1)
                        real = drawn + e if kind == "peg" else drawn - e
                        w.writerow(["p1p", "petg", "flat", kind, size, drawn, rep, f"{real:.3f}", ""])
    return path


def _calibration(tmp_path, **kw):
    learn([_sheet(tmp_path / "s.csv", **kw)], tmp_path)
    return load_calibration("p1p", "petg", tmp_path)


def test_guess_is_labelled_as_a_guess():
    s = drawn_size(22, "press")
    assert s.drawn == 22 and not s.calibrated and "guess" in s.source


@pytest.mark.parametrize("fit,gap", [("press", 0.0), ("snug", 0.15), ("sliding", 0.25), ("loose", 0.4)])
def test_round_trip_gives_the_wanted_gap(tmp_path, fit, gap):
    cal = _calibration(tmp_path)
    hole = drawn_size(21.98, fit, calibration=cal)
    peg = drawn_size(10.02, fit, kind="peg", calibration=cal)
    assert (hole.drawn - 0.12) - 21.98 == pytest.approx(gap, abs=0.002)
    assert 10.02 - (peg.drawn + 0.12) == pytest.approx(gap, abs=0.002)
    assert hole.calibrated and "coupon" in hole.source


def test_part_slightly_over_the_tested_size_is_fine_but_far_is_not(tmp_path):
    cal = _calibration(tmp_path)
    assert drawn_size(22.03, "press", calibration=cal).error == pytest.approx(0.12)
    with pytest.raises(FitError, match="outside the tested range"):
        drawn_size(30, "press", calibration=cal)


def test_inconsistent_printer_is_refused(tmp_path):
    cal = _calibration(tmp_path, wobble=0.1)  # 0.2 mm between first and third print
    with pytest.raises(FitError, match="varies by 0.20 mm"):
        drawn_size(22, "press", calibration=cal)


def test_too_few_repeats_or_missing_direction_is_refused(tmp_path):
    with pytest.raises(FitError, match="3 are needed"):
        drawn_size(22, "loose", calibration=_calibration(tmp_path, repeats=2))
    with pytest.raises(FitError, match="no upright hole"):
        drawn_size(22, "snug", direction="upright", calibration=_calibration(tmp_path))
    guess = drawn_size(4, "loose", direction="upright", calibration=_calibration(tmp_path))
    assert not guess.calibrated


def test_error_is_interpolated_between_sizes(tmp_path):
    cal = {"printer": "p1p", "filament": "petg", "features": [
        dict(direction="flat", kind="hole", size=s, error=e, spread=0, repeats=3) for s, e in ((5, 0.2), (10, 0.1))]}
    assert drawn_size(7.5, "press", calibration=cal).error == pytest.approx(0.15)


def test_misread_caliper_and_empty_sheet_are_refused(tmp_path):
    p = tmp_path / "s.csv"
    head = ",".join(COLUMNS)
    p.write_text(f"{head}\np1p,petg,flat,hole,22,22.0,1,12.0,\n")
    with pytest.raises(ValueError, match="check the reading"):
        learn([p], tmp_path)
    p.write_text(f"{head}\np1p,petg,flat,hole,22,22.0,1,,\n")
    with pytest.raises(ValueError, match="no measurements"):
        learn([p], tmp_path)


def test_command_line_reports_errors_as_json(tmp_path, capsys):
    assert main(["size", "22", "--fit", "press", "--printer", "p1p", "--calibration", str(tmp_path)]) == 0
    assert '"calibrated": false' in capsys.readouterr().out
    assert main(["learn", str(tmp_path / "missing.csv")]) == 2  # couldn't run, which is not a refused fit
    assert "error" in capsys.readouterr().err


def _raw_sheet(path, rows, encoding="utf-8"):
    head = "printer,filament,direction,kind,nominal,drawn,repeat,measured,feel\n"
    path.write_text(head + "".join(f"p1p,petg,flat,hole,3,{d},{r},{m},\n" for d, r, m in rows), encoding=encoding)
    return path


def test_one_print_of_three_offsets_is_not_three_repeats(tmp_path):
    sheet = _raw_sheet(tmp_path / "s.csv", [(3.0, 1, 2.9), (3.1, 2, 3.0), (3.2, 3, 3.1)])
    [path] = learn([sheet], tmp_path)
    assert yaml.safe_load(path.read_text())["features"][0]["repeats"] == 1


def test_a_sheet_saved_by_excel_with_a_bom_is_read(tmp_path):
    sheet = _raw_sheet(tmp_path / "s.csv", [(3.0, r, 2.9) for r in (1, 2, 3)], encoding="utf-8-sig")
    assert learn([sheet], tmp_path)


def test_command_line_exit_codes_tell_a_refusal_from_bad_input(tmp_path, capsys):
    (tmp_path / "p1p_petg.yaml").write_text("printer: p1p\nfilament: petg\nfeatures: []\n")
    size = ["size", "22", "--printer", "p1p", "--calibration", str(tmp_path), "--fit"]
    assert main([*size, "press"]) == 1
    assert '"verdict": "fail"' in capsys.readouterr().err
    assert main(["learn", str(tmp_path / "missing.csv")]) == 2
    assert '"verdict": "unknown"' in capsys.readouterr().err


@pytest.mark.parametrize("name", ["bambu_p1p", "p1p"])
def test_the_command_line_takes_the_shared_printer_names(tmp_path, capsys, name):
    assert main(["size", "22", "--fit", "press", "--printer", name, "--calibration", str(tmp_path)]) == 0

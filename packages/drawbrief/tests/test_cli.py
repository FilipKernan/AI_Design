import json

import pytest

from drawbrief.brief import Brief
from drawbrief.cli import main

OPEN = """part: bracket
values:
  - name: width
    readings:
      - {value: 40, kind: written, view: front}
      - {value: 42, kind: written, view: top}
"""


@pytest.fixture
def brief(tmp_path):
    path = tmp_path / "brief.yaml"
    path.write_text(OPEN)
    return path


def test_check_then_confirm(brief, capsys):
    assert main(["check", str(brief), "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["diagnostics"][0]["code"] == "I001"
    assert main(["confirm", str(brief), "width", "42"]) == 0
    assert Brief.load(brief).values[0].number == 42


def test_a_refused_confirmation_writes_nothing(brief, capsys):
    assert main(["confirm", str(brief), "depth", "4"]) == 2
    assert brief.read_text() == OPEN and "depth" in capsys.readouterr().err


@pytest.mark.parametrize("text", ["part: [", "just words", ""])
def test_a_file_that_cannot_be_read_is_unknown_without_a_traceback(tmp_path, capsys, text):
    path = tmp_path / "bad.yaml"
    path.write_text(text)
    assert main(["check", str(path), "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["verdict"] == "unknown"


def test_confirming_keeps_the_comments(tmp_path):
    path = tmp_path / "brief.yaml"
    path.write_text("# my bracket\n" + OPEN.replace("  - name: width\n", "  - name: width  # outer width\n"))
    assert main(["confirm", str(path), "width", "42"]) == 0
    text = path.read_text()
    assert "# my bracket" in text and "# outer width" in text and Brief.load(path).values[0].number == 42

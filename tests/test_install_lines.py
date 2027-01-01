"""cadcore isn't on PyPI, so every install line has to bring it from the repo."""
import re
from pathlib import Path

import pytest

PACKAGES = Path(__file__).parents[1] / "packages"
LINES = [(readme, line) for readme in sorted(PACKAGES.glob("*/README.md"))
         for line in re.findall(r"pip install [^`\n#]+", readme.read_text(encoding="utf-8"))]


def test_there_are_install_lines_to_check():
    assert LINES


@pytest.mark.parametrize("readme,line", LINES, ids=[f"{r.parent.name}: {c.strip()}" for r, c in LINES])
def test_install_line_brings_cadcore(readme, line):
    assert "../cadcore" in line

"""cadcore depends on no other package here, and only designcheck may use the other packages."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
PACKAGES = ("cadcore", "printcheck", "fits", "sketchsolve", "designcheck", "drawbrief", "robotexport", "looplink", "organicpart", "loadform", "printtune", "modecheck", "harnesscheck")


def lint(extra_path=None):
    env = {**os.environ, "PYTHONPATH": str(extra_path)} if extra_path else None
    run = [sys.executable, "-c", "from importlinter.cli import lint_imports_command as c; c()", "--no-cache"]
    return subprocess.run(run, cwd=ROOT, env=env, capture_output=True, text=True)


def test_the_repo_keeps_the_direction():
    done = lint()
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize("package,imports", [("cadcore", "printcheck"), ("fits", "printcheck"),
                                             ("printcheck", "designcheck"), ("designcheck", "drawbrief"),
                                             ("designcheck", "printtune")])
def test_a_planted_wrong_import_is_caught(tmp_path, package, imports):
    for name in PACKAGES:
        shutil.copytree(ROOT / "packages" / name / "src" / name, tmp_path / name)
    with (tmp_path / package / "__init__.py").open("a") as f:
        f.write(f"\nimport {imports}\n")
    done = lint(tmp_path)
    assert done.returncode == 1 and "BROKEN" in done.stdout, done.stdout + done.stderr

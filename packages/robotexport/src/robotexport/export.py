"""Write a robot's files. Everything is made first, so a refused export writes nothing."""
from __future__ import annotations

from pathlib import Path

from cadcore.report import Diagnostic, Report, Severity, Verdict, run_checks

from .model import Robot
from .writers import WRITERS


MAX_FACES = 200_000  # MuJoCo loads no mesh with more


class MeshCheck:
    name, method = "meshes", "measured"

    def __init__(self, robot: Robot):
        self.robot = robot

    def run(self) -> list[Diagnostic]:
        found = []
        for link in self.robot.links:
            if link.unsound:
                found.append(Diagnostic("R000", Verdict.FAIL, f"{link.name}: a part is open or inside out, so it has no mass",
                                        method=self.method, source=link.name,
                                        fix="close the holes and point every face outwards"))
            faces = sum(len(part.faces) for part in link.parts)
            if faces > MAX_FACES:
                found.append(Diagnostic("R005", Verdict.FAIL, f"{link.name}: {faces} triangles, and MuJoCo loads at most "
                                        f"{MAX_FACES}", value=faces, limit=MAX_FACES, method=self.method,
                                        source=link.name, fix="simplify the mesh or tessellate it more coarsely"))
        return found


class _Warning:
    name, method = "", "static"

    def __init__(self, robot: Robot):
        self.robot = robot

    def warn(self, code, message, fix) -> list[Diagnostic]:
        return [Diagnostic(code, Verdict.PASS, message, Severity.WARNING, method=self.method,
                           source=self.robot.name, fix=fix)]


class LoopCheck(_Warning):
    name = "loops"

    def run(self):
        if not self.robot.closures:
            return []
        names = ", ".join(c.name for c in self.robot.closures)
        return self.warn("R001", f"URDF can't hold a loop: {names} is left out of it",
                         f"apply {self.robot.name}.loops.yaml after loading the URDF, or use the MJCF or SDF file")


class DriveCheck(_Warning):
    name = "drives"

    def run(self):
        if self.robot.effort and self.robot.velocity:
            return []
        return self.warn("R002", "the URDF's effort and velocity limits are placeholders, not your motors'",
                         "give the Robot an effort in N m and a velocity in rad/s")


class LoopLimitCheck(_Warning):
    name = "loop limits"

    def run(self):
        limited = [c.name for c in self.robot.closures if c.limits != (-180.0, 180.0)]
        if not limited:
            return []
        return self.warn("R004", f"MJCF can't limit a loop joint, so the limits of {', '.join(limited)} aren't in it",
                         "limit a driven joint instead, or use the SDF file")


CHECKS = (MeshCheck, LoopCheck, LoopLimitCheck, DriveCheck)


def export(robot: Robot, folder: str | Path) -> Report:
    """Write URDF, MJCF, SDF and meshes (in m) into folder."""
    report = run_checks(robot.name, [cls(robot) for cls in CHECKS])
    if not report.ok:
        return report
    text, meshes = {}, {}
    for writer in WRITERS:
        text.update(writer().files(robot))
    for link in robot.links:
        mesh = link.mesh.copy()
        mesh.apply_scale(0.001)
        meshes[link.name] = mesh.export(file_type="stl")
    folder = Path(folder)
    (folder / "meshes" / robot.name).mkdir(parents=True, exist_ok=True)
    for name, data in meshes.items():
        (folder / "meshes" / robot.name / f"{name}.stl").write_bytes(data)
    (folder / f"{robot.name}.loops.yaml").unlink(missing_ok=True)  # never leave one a robot no longer has
    for name, content in text.items():
        (folder / name).write_text(content, encoding="utf-8")
    return report

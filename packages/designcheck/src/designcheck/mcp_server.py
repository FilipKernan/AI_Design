"""MCP server, so Claude and other LLM apps can check designs and part clashes. Lengths are mm, angles degrees."""
from __future__ import annotations

from dataclasses import asdict
from pathlib import Path

from mcp.server.mcpserver import MCPServer

from .formulas import FORMULAS, PULLOUT_SAFETY, Limit, judge
from .run import answer_apart, undecided

server = MCPServer("designcheck")


@server.tool()
def check_design(file_path: str, fast: bool = False) -> dict:
    """Check every Design in a Python file: units, requirements and proofs, then geometry.

    This runs the file, so only give it files you would run yourself. Set fast to skip geometry.
    """
    return answer_apart(file_path, fast)


@server.tool()
def sweep_design(file_path: str) -> dict:
    """Build every Design in a Python file at its range limits and random sizes, to find CAD that breaks.

    This runs the file. Passing covers only the sizes tried.
    """
    return answer_apart(file_path, mode="sweep")


@server.tool()
def tolerance_odds(file_path: str) -> dict:
    """How often parts made within their tolerances meet each Design's requirements. This runs the file."""
    return answer_apart(file_path, mode="odds")


@server.tool()
def calculate(formula: str, inputs: dict[str, float], limit: float | None = None, unit: str = "",
              source: str = "", safety: float | None = None) -> dict:
    """Work out a hand calculation, and judge it if given a limit. Never do this arithmetic yourself.

    formula is one of cantilever_stress, cantilever_deflection, holding_torque, wheel_torque or
    thread_pullout. Units are mm, g, N, N·mm and MPa. A limit needs its unit and where it came from;
    for thread_pullout the limit is the load on the thread. The safety factor is 2 unless you give one,
    and 3 for thread_pullout, whose formula is an upper estimate.
    """
    try:
        if formula not in FORMULAS:
            raise ValueError(f"no formula {formula!r}; use one of {', '.join(FORMULAS)}")
        calc = FORMULAS[formula](**inputs)
        if limit is None:
            return asdict(calc)
        against = Limit(limit, unit, source)
        safety = safety if safety is not None else PULLOUT_SAFETY if formula == "thread_pullout" else 2
        report = judge(calc, against, safety)
    except (TypeError, ValueError) as e:
        return undecided(formula, e, "give every input of the formula, and a limit with its unit and source").to_dict()
    return {**report.to_dict(), "result": asdict(calc), "limit": asdict(against), "safety": safety}


def _load(parts: dict[str, str]):
    import trimesh

    if len(parts) < 2:
        raise ValueError("give at least two parts to check against each other")
    for name, path in parts.items():
        if not Path(path).is_file():
            raise ValueError(f"part {name!r}: no file at {path}")
    return {name: trimesh.load(path, force="mesh") for name, path in parts.items()}


@server.tool()
def check_clashes(parts: dict[str, str], joints: list[dict] | None = None, gap: float = 1.0,
                  print_error: float = 0.0, touching: list[list[str]] | None = None,
                  sliding: list[list[str]] | None = None) -> dict:
    """Check part meshes against each other, through the joints' whole ranges.

    parts maps a name to a mesh file (STL, 3MF, OBJ or PLY), each placed where it sits with every joint
    at 0. A joint is {name, parent, child, axis: [x, y, z], limits: [low, high], origin: [x, y, z]}.
    Parts must stay `gap + print_error` mm apart, except pairs listed as touching or sliding.
    """
    try:
        from cadcore.joint import RotatingJoint

        from .clash import check_clashes as check

        report = check(_load(parts), [RotatingJoint(**j) for j in joints or []], gap, print_error,
                       touching or [], sliding or [])
    except Exception as e:  # whatever stopped it, nothing was decided
        return undecided("clearance", e, "correct the part or joint named, then check again").to_dict()
    return report.to_report().to_dict()


@server.tool()
def check_access(parts: dict[str, str], screws: list[dict] | None = None, inserts: list[dict] | None = None,
                 length: float = 50.0, clearance: float = 0.5) -> dict:
    """Check that a hex key reaches each screw and each part can slide into place.

    parts maps a name to a mesh file, each placed as assembled. A screw is {name, head: [x, y, z],
    out: [x, y, z] towards your hand, size: "M3"}. An insert is {part, out: [x, y, z] the way it comes
    out, travel, past: [names already there]}.
    """
    try:
        from .access import Insert, Screw
        from .access import check_access as check

        report = check(_load(parts), [Screw(**s) for s in screws or []], [Insert(**i) for i in inserts or []],
                       length, clearance)
    except Exception as e:  # whatever stopped it, nothing was decided
        return undecided("assembly", e, "correct the part, screw or insert named, then check again").to_dict()
    return report.to_dict()


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()

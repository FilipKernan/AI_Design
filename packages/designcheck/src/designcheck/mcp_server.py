"""MCP server, so Claude and other LLM apps can check designs and part clashes. Lengths are mm, angles degrees."""
from __future__ import annotations

from pathlib import Path

from cadcore.report import worst
from mcp.server.mcpserver import MCPServer

from .run import CannotCheck, check_file, undecided

server = MCPServer("designcheck")


@server.tool()
def check_design(file_path: str, fast: bool = False) -> dict:
    """Check every Design in a Python file: units, requirements and proofs, then geometry.

    This runs the file, so only give it files you would run yourself. Set fast to skip geometry.
    """
    try:
        results = check_file(file_path, fast)
    except CannotCheck as e:
        return undecided(file_path, e, "give the path of a Python file that runs and defines a Design").to_dict()
    return {"verdict": worst(r.to_report().verdict for r in results).value, "designs": [r.to_dict() for r in results]}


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


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()

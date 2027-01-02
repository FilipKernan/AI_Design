"""MCP server, so Claude and other LLM apps can check a part for vibration. Lengths are mm."""
from __future__ import annotations

from cadcore.report import CheckRun, Diagnostic, Report, Verdict
from mcp.server.mcpserver import MCPServer

from .cli import as_dict
from .modes import Box, Mass, Motor, Result, Study, analyze

server = MCPServer("modecheck")


@server.tool()
def check_vibration(part_path: str, held: list[list[list[float]]], motors: list[dict] | None = None,
                    masses: list[dict] | None = None, size: float = 3.0, margin: float = 0.2,
                    filament: str = "petg", modulus: float | None = None) -> dict:
    """Natural frequencies of a part, and whether a motor would set it ringing. Needs Gmsh and CalculiX.

    part_path is a STEP, STL or 3MF file in mm. held is a list of boxes [[x, y, z low], [x, y, z high]]
    around the faces bolted down. A motor is {name, rpm, harmonics}. A mass is {grams, box} for something
    bolted on. The part is treated as solid and held rigidly.
    """
    try:
        study = Study("part", part_path, [Box(*b) for b in held], [Motor(**m) for m in motors or []],
                      [Mass(m["grams"], Box(*m["box"])) for m in masses or []], size, margin,
                      filament=filament, modulus=modulus)
    except (KeyError, TypeError, ValueError) as e:
        found = Diagnostic("V000", Verdict.UNKNOWN, f"{type(e).__name__}: {e}", method="static", source="input",
                           fix="correct the value named, then check again")
        return as_dict(Result((), Report(part_path, (CheckRun("input", "static", (found,)),))))
    return as_dict(analyze(study))


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()

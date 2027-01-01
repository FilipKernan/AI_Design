"""MCP server, so Claude and other LLM apps can call printcheck."""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from .check import check
from .profiles import available

server = MCPServer("printcheck")


@server.tool()
def check_print(
    part_path: str, printer: str, filament: str, nozzle_diameter: float | None = None, layer_height: float = 0.2,
    slice: bool = False, infill: float = 15, slicer_config: str | None = None,
) -> dict:
    """Check a part file (STL, 3MF, OBJ, PLY or STEP) for 3D-printing problems.

    printer and filament are built-in names (see list_profiles) or paths to .yaml profiles.
    Lengths are mm. Each issue has a measured value, its limit and a location in the part's
    coordinates. The part is checked as it sits, with +Z up. Set slice to get filament and
    support weight from PrusaSlicer; print time also needs slicer_config.
    """
    return check(part_path, printer, filament, nozzle_diameter=nozzle_diameter, layer_height=layer_height,
                 slice=slice, infill=infill, slicer_config=slicer_config).to_dict()


@server.tool()
def list_profiles() -> dict:
    """List the built-in printer and filament names."""
    return {kind: available(kind) for kind in ("printers", "filaments")}


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()

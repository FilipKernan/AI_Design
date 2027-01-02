"""MCP server, so Claude and other LLM apps can call harnesscheck."""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from .run import check_file

server = MCPServer("harnesscheck")


@server.tool()
def check_wiring(harness_path: str, spice: bool = True) -> list[dict]:
    """Check every Harness in a Python file. This runs the file.

    Lengths are mm, currents A, voltages V. spice cross-checks the voltages with ngspice.
    """
    return [r.to_dict() for r in check_file(harness_path, spice)[1]]


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()

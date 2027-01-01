"""MCP server, so Claude and other LLM apps can size fits and make coupons. Lengths are mm.

Relative paths, the defaults included, start from the folder the app runs the server in.
"""
from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from .run import FAILURES, coupons, learned, refusal, sized

server = MCPServer("fits")


def _answer(command: str, work, *args) -> dict:
    try:
        return work(*args)
    except FAILURES as err:
        return {**refusal(command, err).to_dict(), "error": str(err)}


@server.tool()
def size_fit(part: float, fit: str, printer: str, filament: str = "petg", kind: str = "hole",
             direction: str = "flat", calibration: str = "calibration") -> dict:
    """The size to draw so a real part fits.

    part is the measured size of the shaft, bearing, screw or bore in mm. printer is p1p or mk3.
    kind is hole, peg or slot; direction is flat or upright. calibration is the folder of measured
    coupons; the answer says whether one was used. Give an absolute path, since a relative one starts from
    the server's folder.
    """
    return _answer("size", sized, part, fit, printer, filament, kind, direction, calibration)


@server.tool()
def write_coupons(printer: str, filament: str = "petg", config: str = "config/coupon.yaml", out: str = "out") -> dict:
    """Write printable test coupons and a blank measurement sheet into the folder `out`. Give absolute paths."""
    return _answer("coupon", coupons, printer, filament, config, out)


@server.tool()
def learn_calibration(sheets: list[str], out: str = "calibration") -> dict:
    """Turn filled-in measurement sheets into calibration files in the folder `out`."""
    return _answer("learn", learned, sheets, out)


def main() -> None:
    server.run()


if __name__ == "__main__":
    main()

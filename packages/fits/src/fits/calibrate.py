"""Turn caliper readings of printed coupons into a calibration file."""
from __future__ import annotations

import csv
from collections import defaultdict
from pathlib import Path
from statistics import median

import yaml

FEELS = {"", "none", "press", "snug", "sliding", "loose"}


def learn(sheets: list[str | Path], out_dir: str | Path) -> list[Path]:
    """Write one calibration file per printer and filament.

    error  = how much a feature moves toward tight: drawn - measured for holes and slots,
             measured - drawn for pegs. Positive means it printed tighter than drawn.
    spread = largest difference in error between repeat prints of the same feature.
    """
    groups: dict = defaultdict(lambda: defaultdict(list))
    for sheet in sheets:
        with open(sheet, newline="", encoding="utf-8-sig") as fh:  # Excel adds a BOM
            for n, row in enumerate(csv.DictReader(fh), start=2):
                text = (row["measured"] or "").strip()
                feel = (row.get("feel") or "").strip().lower()
                if feel not in FEELS:
                    raise ValueError(f"{sheet} line {n}: feel {feel!r} is not one of {sorted(FEELS - {''})}")
                if not text:
                    continue
                drawn, measured = float(row["drawn"]), float(text)
                if abs(measured - drawn) > 1.5:
                    raise ValueError(f"{sheet} line {n}: measured {measured} mm for a {drawn} mm feature; check the reading")
                tight = measured - drawn if row["kind"] == "peg" else drawn - measured
                key = (row["direction"], row["kind"], float(row["nominal"]))
                groups[row["printer"], row["filament"]][key].append((drawn, int(row["repeat"]), tight))
    if not groups:
        raise ValueError("no measurements found; fill in the 'measured' column first")
    written = []
    for (printer, filament), features in groups.items():
        rows = []
        for (direction, kind, nominal), pts in sorted(features.items()):
            by_drawn, prints = defaultdict(list), defaultdict(set)
            for drawn, repeat, tight in pts:
                by_drawn[drawn].append(tight)
                prints[drawn].add(repeat)
            rows.append({
                "direction": direction, "kind": kind, "size": nominal,
                "error": round(median(t for *_, t in pts), 3),
                "spread": round(max(max(v) - min(v) for v in by_drawn.values()), 3),
                "repeats": min(map(len, prints.values())),  # every size needs its repeats
                "readings": len(pts),
            })
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        path = out / f"{printer}_{filament}.yaml"
        path.write_text(yaml.safe_dump({"printer": printer, "filament": filament, "features": rows}, sort_keys=False))
        written.append(path)
    return written

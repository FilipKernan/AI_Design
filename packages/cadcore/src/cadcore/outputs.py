"""Keep track of the files a command wrote, so a later run that fails can't leave them looking current."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path


class Outputs:
    """What one source file put in one output folder. Files of the same name elsewhere are kept apart."""

    def __init__(self, out: str | Path, source: str | Path, tool: str):
        full = Path(source).resolve()
        key = hashlib.sha256(str(full).encode()).hexdigest()[:12]
        self.folder = Path(out)
        self.manifest = self.folder / f".{full.stem}-{key}.{tool}.json"

    def forget(self) -> None:
        """Delete what the last run wrote."""
        if not self.manifest.is_file():
            return
        for name in json.loads(self.manifest.read_text(encoding="utf-8")):
            (self.folder / Path(name).name).unlink(missing_ok=True)
        self.manifest.unlink()

    def record(self, names: list[str]) -> None:
        if names:
            self.folder.mkdir(parents=True, exist_ok=True)
            self.manifest.write_text(json.dumps(names), encoding="utf-8")

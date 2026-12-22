from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .config import ROOT


class Store:
    def __init__(self, root: Path = ROOT) -> None:
        self.root = root

    def load(self, name: str, default: Any) -> Any:
        """A missing file gives the default. A corrupt one raises, so history is never overwritten."""
        path = self.root / "data" / name
        if not path.exists():
            return default
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, type(default)):
            raise ValueError(f"{name} does not contain a {type(default).__name__}")
        return data

    def save(self, name: str, payload: Any) -> None:
        self.write(self.root / "data" / name, json.dumps(payload, indent=2, sort_keys=True) + "\n")

    @staticmethod
    def write(path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".tmp")
        temp.write_text(content, encoding="utf-8", newline="\n")
        temp.replace(path)

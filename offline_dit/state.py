"""Day state: one JSON file that records every clip and every step done to it."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

from .config import Config

_lock = threading.Lock()


def now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class DayState:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.path = cfg.day_dir / "state.json"
        self.data = {"project": cfg.project, "day": cfg.day, "rolls": {}, "clips": {},
                     "expected": [], "events": []}
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))

    def save(self) -> None:
        with _lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)

    # events are the audit trail shown in the camera report
    def log(self, kind: str, message: str, **extra) -> None:
        self.data["events"].append({"time": now(), "kind": kind, "message": message, **extra})

    @property
    def clips(self) -> dict:
        return self.data["clips"]

    @property
    def rolls(self) -> dict:
        return self.data["rolls"]

    def clips_for_roll(self, roll: str) -> list[dict]:
        return [c for c in self.clips.values() if c["roll"] == roll]

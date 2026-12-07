"""Project configuration (one YAML file per production)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class Camera:
    letter: str
    model: str = ""
    codec: str = ""          # expected codec name as ffprobe reports it, e.g. "prores"
    fps: str = ""            # expected frame rate, e.g. "23.976"
    resolution: str = ""     # expected "WIDTHxHEIGHT"
    lut: str = ""            # show LUT (.cube) for dailies


@dataclass
class Destination:
    name: str
    path: Path
    primary: bool = False


@dataclass
class Config:
    project: str
    code: str                       # short code used in names, e.g. "LUM"
    day: str                        # shooting day code, e.g. "D02"
    workdir: Path                   # where state, dailies and reports live
    destinations: list[Destination]
    cameras: dict[str, Camera]
    naming: str = "{code}_{day}_{roll}_ESC{scene}_T{take}"
    cdl_dir: Path | None = None
    delivery_dir: Path | None = None
    hash_format: str = "xxh64"
    dailies: dict = field(default_factory=dict)
    source_path: Path | None = None
    require_separate_drives: bool = True

    @property
    def day_dir(self) -> Path:
        return self.workdir / self.code / self.day

    @property
    def primary(self) -> Destination:
        for d in self.destinations:
            if d.primary:
                return d
        return self.destinations[0]

    @property
    def backups(self) -> list[Destination]:
        p = self.primary
        return [d for d in self.destinations if d is not p]

    def camera_for_roll(self, roll: str) -> Camera | None:
        return self.cameras.get(roll[:1].upper())

    def clip_name(self, roll: str, scene: str, take: str) -> str:
        return self.naming.format(code=self.code, day=self.day, roll=roll,
                                  scene=str(scene).zfill(2), take=str(take).zfill(2))


def _path(value: str | None, base: Path) -> Path | None:
    if not value:
        return None
    p = Path(os.path.expandvars(os.path.expanduser(value)))
    return p if p.is_absolute() else (base / p).resolve()


def load_config(path: str | os.PathLike | None = None) -> Config:
    """Load the project YAML. Falls back to $OFFLINE_DIT_CONFIG."""
    path = path or os.environ.get("OFFLINE_DIT_CONFIG")
    if not path:
        raise FileNotFoundError("No config given. Pass a path or set OFFLINE_DIT_CONFIG.")
    path = Path(path).expanduser().resolve()
    base = path.parent
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))

    dests = [Destination(name=d["name"], path=_path(d["path"], base), primary=bool(d.get("primary")))
             for d in raw.get("destinations", [])]
    if not dests:
        raise ValueError("Config needs at least one destination.")

    cams = {}
    for letter, c in (raw.get("cameras") or {}).items():
        cams[letter.upper()] = Camera(letter=letter.upper(), model=c.get("model", ""),
                                      codec=c.get("codec", ""), fps=str(c.get("fps", "")),
                                      resolution=c.get("resolution", ""),
                                      lut=str(_path(c.get("lut"), base) or ""))

    return Config(
        project=raw.get("project", "Untitled"),
        code=raw.get("code", "PRJ"),
        day=raw.get("day", "D01"),
        workdir=_path(raw.get("workdir", "./offline-dit-work"), base),
        destinations=dests,
        cameras=cams,
        naming=raw.get("naming", Config.naming),
        cdl_dir=_path(raw.get("cdl_dir"), base),
        delivery_dir=_path(raw.get("delivery_dir"), base),
        hash_format=raw.get("hash_format", "xxh64"),
        dailies=raw.get("dailies") or {},
        source_path=path,
        require_separate_drives=bool(raw.get("require_separate_drives", True)),
    )

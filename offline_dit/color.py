"""ASC CDL + show LUT, baked into one .cube that ffmpeg's lut3d applies to dailies.

Order follows ASC practice: CDL (slope, offset, power, saturation) in camera
log space first, then the show LUT (log -> display).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np


@dataclass
class CDL:
    slope: tuple[float, float, float] = (1.0, 1.0, 1.0)
    offset: tuple[float, float, float] = (0.0, 0.0, 0.0)
    power: tuple[float, float, float] = (1.0, 1.0, 1.0)
    sat: float = 1.0
    id: str = ""

    @property
    def is_identity(self) -> bool:
        return self == CDL(id=self.id)

    def apply(self, rgb: np.ndarray) -> np.ndarray:
        out = rgb * np.array(self.slope) + np.array(self.offset)
        out = np.clip(out, 0.0, None) ** np.array(self.power)
        if self.sat != 1.0:
            luma = out @ np.array([0.2126, 0.7152, 0.0722])
            out = luma[..., None] + self.sat * (out - luma[..., None])
        return np.clip(out, 0.0, 1.0)


def _floats(text: str | None, n: int) -> tuple:
    vals = tuple(float(x) for x in (text or "").split())
    if len(vals) != n:
        raise ValueError(f"Expected {n} numbers, got {text!r}")
    return vals


def read_cdl(path: str | Path) -> CDL:
    """Read .cdl / .cc / .ccc (first ColorCorrection)."""
    root = ET.parse(path).getroot()
    def find(tag):
        return next((e for e in root.iter() if e.tag.split("}")[-1] == tag), None)
    cc = find("ColorCorrection")
    cdl = CDL(id=(cc.get("id", "") if cc is not None else ""))
    if (e := find("Slope")) is not None:
        cdl.slope = _floats(e.text, 3)
    if (e := find("Offset")) is not None:
        cdl.offset = _floats(e.text, 3)
    if (e := find("Power")) is not None:
        cdl.power = _floats(e.text, 3)
    if (e := find("Saturation")) is not None:
        cdl.sat = float(e.text)
    return cdl


def write_cdl(cdl: CDL, path: str | Path) -> Path:
    path = Path(path)
    f = lambda t: " ".join(f"{v:.6f}" for v in t)
    path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<ColorDecisionList xmlns="urn:ASC:CDL:v1.01">\n'
        f'  <ColorDecision><ColorCorrection id="{cdl.id}">\n'
        f'    <SOPNode><Slope>{f(cdl.slope)}</Slope><Offset>{f(cdl.offset)}</Offset><Power>{f(cdl.power)}</Power></SOPNode>\n'
        f'    <SatNode><Saturation>{cdl.sat:.6f}</Saturation></SatNode>\n'
        '  </ColorCorrection></ColorDecision>\n</ColorDecisionList>\n', encoding="utf-8")
    return path


def read_cube(path: str | Path) -> np.ndarray:
    """Return LUT as array [b][g][r][3] (cube order: red changes fastest)."""
    size, rows = None, []
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.upper().startswith("LUT_3D_SIZE"):
            size = int(line.split()[1])
        elif line[0].isdigit() or line[0] in "-.":
            rows.append([float(x) for x in line.split()[:3]])
    if not size or len(rows) != size ** 3:
        raise ValueError(f"{path}: not a valid 3D .cube")
    return np.array(rows).reshape(size, size, size, 3)


def write_cube(lut: np.ndarray, path: str | Path, title: str = "Offline DIT") -> Path:
    size = lut.shape[0]
    path = Path(path)
    with open(path, "w", encoding="utf-8") as f:
        f.write(f'TITLE "{title}"\nLUT_3D_SIZE {size}\n')
        for b in range(size):
            for g in range(size):
                for r in range(size):
                    v = lut[b, g, r]
                    f.write(f"{v[0]:.6f} {v[1]:.6f} {v[2]:.6f}\n")
    return path


def sample_cube(lut: np.ndarray, rgb: np.ndarray) -> np.ndarray:
    """Trilinear lookup of rgb (N,3 in 0..1) in a [b][g][r] LUT."""
    n = lut.shape[0] - 1
    x = np.clip(rgb, 0, 1) * n
    i0 = np.floor(x).astype(int).clip(0, n - 1)
    f = x - i0
    r0, g0, b0 = i0[:, 0], i0[:, 1], i0[:, 2]
    fr, fg, fb = f[:, 0:1], f[:, 1:2], f[:, 2:3]
    def L(db, dg, dr):
        return lut[b0 + db, g0 + dg, r0 + dr]
    c00 = L(0, 0, 0) * (1 - fr) + L(0, 0, 1) * fr
    c01 = L(0, 1, 0) * (1 - fr) + L(0, 1, 1) * fr
    c10 = L(1, 0, 0) * (1 - fr) + L(1, 0, 1) * fr
    c11 = L(1, 1, 0) * (1 - fr) + L(1, 1, 1) * fr
    c0 = c00 * (1 - fg) + c01 * fg
    c1 = c10 * (1 - fg) + c11 * fg
    return c0 * (1 - fb) + c1 * fb


def bake(cdl: CDL | None, lut_path: str | Path | None, out: str | Path, size: int = 33) -> Path:
    """Write one .cube = show LUT(CDL(x)). Either part may be missing."""
    grid = np.linspace(0, 1, size)
    b, g, r = np.meshgrid(grid, grid, grid, indexing="ij")
    rgb = np.stack([r, g, b], axis=-1).reshape(-1, 3)
    if cdl:
        rgb = cdl.apply(rgb)
    if lut_path:
        rgb = sample_cube(read_cube(lut_path), rgb)
    return write_cube(rgb.reshape(size, size, size, 3), out,
                      title=f"Offline DIT {cdl.id if cdl else ''} + {Path(lut_path).name if lut_path else 'no LUT'}")

"""Generate the two example show LUTs (simple log -> display curves made for this demo, not vendor LUTs)."""

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from offline_dit.color import write_cube  # noqa: E402


def curve(x, gain, lift, contrast):
    y = np.clip((x - lift) * gain, 0, 1)
    return 0.5 + (y - 0.5) * contrast / (1 + np.abs(y - 0.5) * (contrast - 1) * 2)


def make(out, gain, lift, contrast, warm):
    n = 33
    g = np.linspace(0, 1, n)
    b, gg, r = np.meshgrid(g, g, g, indexing="ij")
    rgb = np.stack([r, gg, b], axis=-1)
    y = curve(rgb, gain, lift, contrast)
    y[..., 0] *= 1 + warm
    y[..., 2] *= 1 - warm
    write_cube(np.clip(y, 0, 1), out, title=Path(out).stem)


here = Path(__file__).resolve().parents[1] / "examples" / "luts"
here.mkdir(parents=True, exist_ok=True)
make(here / "LUM_Show_LogC4_v2.cube", 1.45, 0.09, 1.25, 0.03)
make(here / "LUM_Show_SLog3_v2.cube", 1.55, 0.10, 1.2, 0.02)
print("written", *sorted(p.name for p in here.glob("*.cube")))

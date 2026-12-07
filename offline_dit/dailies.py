"""Dailies: show LUT + per-scene CDL, timecode and clip burn-ins, H.264 for editorial."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from . import color
from .config import Config
from .state import DayState


def _font(cfg: Config) -> str:
    if cfg.dailies.get("font"):
        return cfg.dailies["font"]
    if shutil.which("fc-match"):
        out = subprocess.run(["fc-match", "-f", "%{file}", "DejaVu Sans:bold"], capture_output=True, text=True)
        if out.returncode == 0 and out.stdout:
            return out.stdout
    return ""


def _esc(text: str) -> str:
    """Escape text for an ffmpeg drawtext option inside a filtergraph."""
    return text.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'").replace(",", "\\,").replace(";", "\\;")


def scene_cdl(cfg: Config, scene: str) -> color.CDL | None:
    if not cfg.cdl_dir or not scene:
        return None
    for name in (f"ESC{str(scene).zfill(2)}", f"SC{str(scene).zfill(2)}", str(scene)):
        for ext in (".cdl", ".cc", ".ccc"):
            p = cfg.cdl_dir / f"{name}{ext}"
            if p.exists():
                return color.read_cdl(p)
    return None


def make_dailies(cfg: Config, state: DayState, roll: str | None = None, overwrite: bool = False) -> dict:
    """Render dailies for one roll (or all). Needs the roll analyzed first."""
    clips = [c for c in state.clips.values() if (roll is None or c["roll"] == roll.upper())
             and c.get("metadata", {}).get("codec")]
    if not clips:
        raise ValueError("No analyzed video clips. Run analyze_roll first.")
    d = cfg.dailies
    width, bitrate = int(d.get("width", 1920)), d.get("bitrate", "10M")
    out_dir = cfg.day_dir / "dailies"
    lut_dir = cfg.day_dir / "luts"
    out_dir.mkdir(parents=True, exist_ok=True)
    lut_dir.mkdir(parents=True, exist_ok=True)
    font = _font(cfg)
    done, failed = [], []
    for c in sorted(clips, key=lambda c: c["id"]):
        m = c["metadata"]
        cam = cfg.cameras.get(c["camera"])
        cdl = scene_cdl(cfg, c["scene"])
        show_lut = cam.lut if cam and cam.lut else None
        baked = None
        if cdl or show_lut:
            key = f"{c['camera']}_{cdl.id if cdl else 'nocdl'}"
            baked = lut_dir / f"{key}.cube"
            if not baked.exists():
                color.bake(cdl, show_lut, baked)
        name = c.get("editorial_name") or f"{cfg.code}_{cfg.day}_{c['roll']}_{c['name']}"
        out = out_dir / f"{name}.mp4"
        old = c.get("daily")
        if old and Path(old) != out and Path(old).exists():
            Path(old).unlink()  # clip was renamed (scene/take assigned): replace its old daily
        if out.exists() and not overwrite:
            c["daily"] = str(out)
            done.append({"clip": c["id"], "daily": str(out), "skipped": True})
            continue
        size = max(12, width // 48)
        ff = f"fontfile='{font}':" if font else ""
        vf = []
        if baked:
            vf.append(f"lut3d=file='{baked}'")
        vf.append(f"scale={width}:-2:flags=lanczos")
        label = f"{c['roll']}  {('ESC ' + c['scene'] + '  T' + c['take']) if c['scene'] else c['name']}"
        vf.append(f"drawtext={ff}text='{_esc(label)}':fontsize={size}:fontcolor=white:box=1:boxcolor=black@0.55:boxborderw=8:x=24:y=h-th-24")
        if m.get("timecode"):
            vf.append(f"drawtext={ff}timecode='{_esc(m['timecode'])}':rate={m['fps_rational']}:fontsize={size}:"
                      f"fontcolor=white:box=1:boxcolor=black@0.55:boxborderw=8:x=w-tw-24:y=h-th-24")
        if cdl or show_lut:
            tag = " + ".join(x for x in [cdl.id if cdl else "", Path(show_lut).name if show_lut else ""] if x)
            vf.append(f"drawtext={ff}text='{_esc(tag)}':fontsize={int(size*0.7)}:fontcolor=white@0.8:x=24:y=24")
        vf.append("format=yuv420p")
        cmd = ["ffmpeg", "-v", "error", "-y", "-i", c["primary_path"], "-vf", ",".join(vf),
               "-c:v", "libx264", "-preset", d.get("preset", "medium"), "-b:v", str(bitrate),
               "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
        cmd += ["-c:a", "aac", "-b:a", "192k"] if m.get("audio_channels") else ["-an"]
        if m.get("timecode"):
            cmd += ["-timecode", m["timecode"]]
        cmd.append(str(out))
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            failed.append({"clip": c["id"], "error": r.stderr.strip()[-500:]})
            continue
        c["daily"] = str(out)
        c["daily_color"] = {"cdl": cdl.__dict__ if cdl else None, "lut": show_lut, "baked": str(baked) if baked else None}
        done.append({"clip": c["id"], "daily": str(out), "cdl": cdl.id if cdl else None,
                     "lut": Path(show_lut).name if show_lut else None})
    state.log("dailies", f"{len(done)} dailies, {len(failed)} failed", roll=roll or "ALL")
    state.save()
    return {"rendered": done, "failed": failed, "folder": str(out_dir)}

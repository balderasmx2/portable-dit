"""ffprobe wrappers: technical metadata and frame-timing checks."""

from __future__ import annotations

import json
import subprocess
from fractions import Fraction
from pathlib import Path

VIDEO_EXT = {".mov", ".mp4", ".mxf", ".mkv", ".avi", ".m4v", ".braw", ".r3d", ".ari", ".crm"}
AUDIO_EXT = {".wav", ".bwf", ".aif", ".aiff"}


def _run(args: list[str]) -> dict:
    out = subprocess.run(args, capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip() or "ffprobe failed")
    return json.loads(out.stdout or "{}")


def fps_label(rate: str) -> str:
    """'24000/1001' -> '23.976'."""
    try:
        f = Fraction(rate)
    except (ValueError, ZeroDivisionError):
        return rate
    if f == 0:
        return "0"
    return f"{float(f):.3f}".rstrip("0").rstrip(".")


def probe(path: str | Path) -> dict:
    """Return a flat metadata dict for one media file."""
    d = _run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)])
    fmt = d.get("format", {})
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), None)
    a = [s for s in d.get("streams", []) if s.get("codec_type") == "audio"]
    tags = {k.lower(): val for k, val in (fmt.get("tags") or {}).items()}
    if v:
        tags.update({k.lower(): val for k, val in (v.get("tags") or {}).items() if k.lower() not in tags})
    meta = {
        "container": fmt.get("format_name", ""),
        "duration": round(float(fmt.get("duration", 0) or 0), 3),
        "size": int(fmt.get("size", 0) or 0),
        "bitrate": int(fmt.get("bit_rate", 0) or 0),
        "timecode": tags.get("timecode", ""),
        "reel": tags.get("reel_name", "") or tags.get("com.apple.proapps.reel", ""),
        "camera_model": tags.get("com.apple.quicktime.model", "") or tags.get("model", ""),
        "audio_channels": sum(int(s.get("channels", 0) or 0) for s in a),
        "audio_rate": int(a[0].get("sample_rate", 0)) if a else 0,
    }
    if v:
        rate = v.get("r_frame_rate") or v.get("avg_frame_rate") or "0/1"
        meta.update({
            "codec": v.get("codec_name", ""),
            "profile": v.get("profile", ""),
            "width": int(v.get("width", 0)),
            "height": int(v.get("height", 0)),
            "resolution": f"{v.get('width', 0)}x{v.get('height', 0)}",
            "fps_rational": rate,
            "fps": fps_label(rate),
            "pix_fmt": v.get("pix_fmt", ""),
            "color_transfer": v.get("color_transfer", ""),
            "color_primaries": v.get("color_primaries", ""),
            "frames": int(v.get("nb_frames", 0) or 0),
        })
        if not meta["timecode"]:
            meta["timecode"] = (v.get("tags") or {}).get("timecode", "")
    return meta


def frame_timing(path: str | Path, fps_rational: str) -> dict:
    """Look for dropped or duplicated frames from packet timestamps.

    Reports gaps bigger than 1.5 frame durations (dropped frames) and
    repeated timestamps (duplicates). Detection only: never modifies media.
    """
    d = _run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
              "packet=pts_time", "-print_format", "json", str(path)])
    pts = sorted(float(p["pts_time"]) for p in d.get("packets", []) if p.get("pts_time") not in (None, "N/A"))
    try:
        frame = 1 / float(Fraction(fps_rational))
    except (ValueError, ZeroDivisionError):
        return {"checked": False, "reason": "unknown frame rate"}
    drops, dups = [], []
    for prev, cur in zip(pts, pts[1:]):
        gap = cur - prev
        if gap > frame * 1.5:
            drops.append({"at": round(prev, 3), "missing_frames": round(gap / frame) - 1})
        elif gap < frame * 0.1:
            dups.append(round(cur, 3))
    return {"checked": True, "packets": len(pts), "dropped": drops, "duplicates": len(dups)}


def is_media(path: Path) -> bool:
    return path.suffix.lower() in VIDEO_EXT | AUDIO_EXT


def is_video(path: Path) -> bool:
    return path.suffix.lower() in VIDEO_EXT

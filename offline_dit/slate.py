"""Slate frames: grab the first seconds of a clip as stills the local model (or OCR) can read."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

from .config import Config
from .state import DayState


def extract_slate_frames(clip_id: str, cfg: Config, state: DayState, seconds: float = 4.0, count: int = 4) -> dict:
    c = state.clips.get(clip_id)
    if not c:
        raise ValueError(f"Unknown clip {clip_id}")
    out = cfg.day_dir / "slates" / clip_id.replace("/", "_")
    out.mkdir(parents=True, exist_ok=True)
    fps = count / seconds
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-t", str(seconds), "-i", c["primary_path"],
                    "-vf", f"fps={fps},scale=1280:-2", "-q:v", "3", str(out / "slate_%02d.jpg")], check=True)
    frames = sorted(str(p) for p in out.glob("slate_*.jpg"))
    text, parsed = "", None
    if shutil.which("tesseract"):  # local OCR; the slate is at the head of the clip
        for f in frames[:2]:
            r = subprocess.run(["tesseract", f, "-", "--psm", "6"], capture_output=True, text=True)
            text = r.stdout.strip()
            parsed = parse_slate(text)
            if parsed:
                break
    c["slate_frames"] = frames
    c["slate_ocr"] = {"text": text, "parsed": parsed}
    state.save()
    return {"clip": clip_id, "frames": frames, "ocr_text": text, "parsed": parsed,
            "ocr_available": bool(shutil.which("tesseract")),
            "hint": "If parsed is empty, look at the frames, then call assign_clips. Rename only copies, never originals."}


_SLATE = {
    "roll": re.compile(r"\b(?:ROLL|ROLLO|REEL|CAM ROLL)\s*[:#]?\s*([A-Z]\s?\d{3})", re.I),
    "scene": re.compile(r"\b(?:SCENE|SC|ESC(?:ENA)?)\s*[:#.]?\s*(\d{1,4}[A-Z]?)", re.I),
    "take": re.compile(r"\b(?:TAKE|TK|TOMA|T)\s*[:#.]?\s*(\d{1,3})", re.I),
}


def parse_slate(text: str) -> dict | None:
    """Pull roll/scene/take from slate OCR text. Returns None unless scene and take are both found."""
    found = {}
    for key, rx in _SLATE.items():
        m = rx.search(text or "")
        if m:
            found[key] = m.group(1).replace(" ", "").upper()
    if "scene" in found and "take" in found:
        found["take"] = str(int(found["take"]))
        return found
    return None

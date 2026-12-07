"""Per-clip metadata, checks against the camera setup, and call sheet vs what was shot."""

from __future__ import annotations

from collections import defaultdict

from pathlib import Path

from . import probe as P
from .config import Config
from .state import DayState


def _close_fps(a: str, b: str) -> bool:
    try:
        return abs(float(a) - float(b)) < 0.01
    except ValueError:
        return a == b


def analyze_roll(roll: str, cfg: Config, state: DayState, check_timing: bool = True) -> dict:
    """Probe every clip of a roll from the PRIMARY copy and raise alerts.

    Alerts: format different from the camera setup, missing timecode,
    dropped or duplicated frames (detected only, never fixed here).
    """
    roll = roll.upper()
    clips = state.clips_for_roll(roll)
    if not clips:
        raise ValueError(f"No clips for roll {roll}. Offload it first.")
    cam = cfg.camera_for_roll(roll)
    out = []
    for c in clips:
        alerts = []
        try:
            m = P.probe(c["primary_path"])
        except Exception as e:
            c["metadata"], c["alerts"] = {}, [f"unreadable: {e}"]
            out.append({"clip": c["id"], "alerts": c["alerts"]})
            continue
        if cam and m.get("codec"):
            if cam.codec and cam.codec.lower() not in m["codec"].lower():
                alerts.append(f"codec {m['codec']} (expected {cam.codec})")
            if cam.fps and not _close_fps(m.get("fps", ""), cam.fps):
                alerts.append(f"fps {m.get('fps')} (expected {cam.fps})")
            if cam.resolution and m.get("resolution") != cam.resolution:
                alerts.append(f"resolution {m.get('resolution')} (expected {cam.resolution})")
        if P.is_video(Path(c["primary_path"])) and not m.get("timecode"):
            alerts.append("no timecode in metadata")
        if check_timing and m.get("fps_rational"):
            t = P.frame_timing(c["primary_path"], m["fps_rational"])
            m["timing"] = t
            if t.get("dropped"):
                n = sum(d["missing_frames"] for d in t["dropped"])
                alerts.append(f"{n} dropped frame(s) at {', '.join(str(d['at']) + 's' for d in t['dropped'][:5])}")
            if t.get("duplicates"):
                alerts.append(f"{t['duplicates']} duplicated frame timestamp(s)")
        c["metadata"], c["alerts"] = m, alerts
        out.append({"clip": c["id"], "codec": m.get("codec"), "resolution": m.get("resolution"),
                    "fps": m.get("fps"), "duration": m.get("duration"), "timecode": m.get("timecode"),
                    "alerts": alerts})
    state.log("analyzed", f"{roll}: {len(clips)} clips, {sum(1 for o in out if o['alerts'])} with alerts", roll=roll)
    state.save()
    return {"roll": roll, "camera": cam.model if cam else "", "clips": out}


def assign(assignments: list[dict], state: DayState, cfg: Config) -> dict:
    """Set scene/take per clip. Each item: {clip, scene, take, source?}.

    `clip` may be the clip id ("A008/clip.mov") or the original file stem.
    The editorial name is built from the naming convention; originals keep their names.
    """
    done, unknown = [], []
    by_stem = {c["name"]: c for c in state.clips.values()}
    for a in assignments:
        c = state.clips.get(a["clip"]) or by_stem.get(a["clip"])
        if not c:
            unknown.append(a["clip"])
            continue
        c["scene"], c["take"] = str(a["scene"]), str(a["take"])
        c["assigned_by"] = a.get("source", "agent")
        c["editorial_name"] = cfg.clip_name(c["roll"], c["scene"], c["take"])
        done.append({"clip": c["id"], "editorial_name": c["editorial_name"]})
    state.save()
    return {"assigned": done, "unknown_clips": unknown}


def set_expected(rows: list[dict], state: DayState) -> dict:
    """Store the takes the call sheet / script supervisor report says were shot.

    Each row: {roll, scene, take, camera?, circled?, note?}.
    """
    clean = []
    for r in rows:
        clean.append({"roll": str(r.get("roll", "")).upper(), "scene": str(r["scene"]),
                      "take": str(r["take"]), "camera": str(r.get("camera", "")).upper(),
                      "circled": bool(r.get("circled", False)), "note": r.get("note", "")})
    state.data["expected"] = clean
    state.log("expected_set", f"{len(clean)} expected takes loaded")
    state.save()
    return {"expected_takes": len(clean)}


def compare(state: DayState) -> dict:
    """Call sheet vs what was shot: missing rolls and takes, extra or unassigned clips."""
    expected = state.data.get("expected", [])
    clips = list(state.clips.values())
    got = {(c["roll"], c["scene"], c["take"]) for c in clips if c["scene"]}
    exp_keys = {(e["roll"], e["scene"], e["take"]) for e in expected}

    exp_rolls = {e["roll"] for e in expected if e["roll"]}
    have_rolls = set(state.rolls)
    missing_rolls = sorted(exp_rolls - have_rolls)
    unexpected_rolls = sorted(have_rolls - exp_rolls) if exp_rolls else []

    missing_takes = [e for e in expected if (e["roll"], e["scene"], e["take"]) not in got
                     and e["roll"] in have_rolls]
    extra = [{"clip": c["id"], "scene": c["scene"], "take": c["take"]} for c in clips
             if c["scene"] and (c["roll"], c["scene"], c["take"]) not in exp_keys]
    unassigned = [c["id"] for c in clips if not c["scene"]]

    per_roll = defaultdict(lambda: {"expected": 0, "received": 0})
    for e in expected:
        per_roll[e["roll"]]["expected"] += 1
    for c in clips:
        per_roll[c["roll"]]["received"] += 1

    circled_missing = [e for e in missing_takes if e["circled"]]
    result = {
        "expected_takes": len(expected), "received_clips": len(clips),
        "missing_rolls": missing_rolls, "unexpected_rolls": unexpected_rolls,
        "missing_takes": missing_takes, "missing_circled_takes": circled_missing,
        "extra_clips": extra, "unassigned_clips": unassigned,
        "per_roll": dict(per_roll),
        "format_alerts": [{"clip": c["id"], "alerts": c["alerts"]} for c in clips if c.get("alerts")],
    }
    state.data["comparison"] = result
    state.save()
    return result

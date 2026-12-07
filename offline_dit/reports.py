"""Editorial handoff and paperwork: camera report PDF, ALE, CMX3600 EDL, OTIO timeline, CSV."""

from __future__ import annotations

import csv
import shutil
from fractions import Fraction
from pathlib import Path

import opentimelineio as otio

from .config import Config
from .ingest import card_status
from .state import DayState, now


def _rate(c: dict) -> float:
    try:
        return float(Fraction(c["metadata"].get("fps_rational", "24/1")))
    except (ValueError, ZeroDivisionError, KeyError):
        return 24.0


def _tc_range(c: dict) -> tuple[str, str, otio.opentime.TimeRange]:
    m = c.get("metadata", {})
    rate = _rate(c)
    frames = m.get("frames") or round(m.get("duration", 0) * rate)
    tc = m.get("timecode") or "00:00:00:00"
    start = otio.opentime.from_timecode(tc.replace(";", ":"), rate)
    dur = otio.opentime.RationalTime(frames, rate)
    drop = ";" in tc
    end = otio.opentime.to_timecode(start + dur, rate, drop)
    return otio.opentime.to_timecode(start, rate, drop), end, otio.opentime.TimeRange(start, dur)


def _ordered(state: DayState) -> list[dict]:
    def key(c):
        s = c.get("scene") or "zzz"
        return (s.zfill(4), (c.get("take") or "").zfill(3), c["roll"], c["file"])
    return sorted((c for c in state.clips.values() if c.get("metadata", {}).get("codec")), key=key)


def _name(c: dict, cfg: Config) -> str:
    return c.get("editorial_name") or f"{cfg.code}_{cfg.day}_{c['roll']}_{c['name']}"


def write_ale(cfg: Config, state: DayState, path: Path) -> Path:
    clips = _ordered(state)
    fps = clips[0]["metadata"].get("fps", "23.976") if clips else "23.976"
    cols = ["Name", "Tracks", "Start", "End", "Tape", "Source File", "Scene", "Take",
            "Camera", "Roll", "Codec", "Resolution", "FPS", "Hash xxh64", "DIT Alerts"]
    lines = ["Heading", "FIELD_DELIM\tTABS", "VIDEO_FORMAT\t1080", "AUDIO_FORMAT\t48khz",
             f"FPS\t{fps}", "", "Column", "\t".join(cols), "", "Data"]
    for c in clips:
        m = c["metadata"]
        start, end, _ = _tc_range(c)
        tracks = "V" + "".join(f"A{i+1}" for i in range(min(m.get("audio_channels", 0), 8)))
        row = [_name(c, cfg), tracks, start, end, c["roll"], Path(c["file"]).name, c.get("scene", ""),
               c.get("take", ""), c["camera"], c["roll"], m.get("codec", ""), m.get("resolution", ""),
               m.get("fps", ""), c.get("hash", ""), "; ".join(c.get("alerts", []))]
        lines.append("\t".join(str(x).replace("\t", " ") for x in row))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def write_edl(cfg: Config, state: DayState, path: Path) -> Path:
    """CMX3600 string-out of the day's clips, in scene/take order."""
    clips = _ordered(state)
    lines = [f"TITLE: {cfg.code}_{cfg.day}_DAILIES", "FCM: NON-DROP FRAME", ""]
    rec = otio.opentime.from_timecode("01:00:00:00", _rate(clips[0]) if clips else 24.0)
    for i, c in enumerate(clips, 1):
        rate = _rate(c)
        s, e, tr = _tc_range(c)
        rec_in = otio.opentime.to_timecode(rec, rate)
        rec = rec + otio.opentime.RationalTime(tr.duration.value, rate)
        rec_out = otio.opentime.to_timecode(rec, rate)
        tape = c["roll"][:8]
        lines.append(f"{i:03d}  {tape:<8} V     C        {s} {e} {rec_in} {rec_out}")
        lines.append(f"* FROM CLIP NAME: {_name(c, cfg)}")
        lines.append(f"* SOURCE FILE: {Path(c['file']).name}")
        if c.get("daily_color", {}) and c["daily_color"].get("cdl"):
            cdl = c["daily_color"]["cdl"]
            lines.append("*ASC_SOP ({} {} {})({} {} {})({} {} {})".format(*cdl["slope"], *cdl["offset"], *cdl["power"]))
            lines.append(f"*ASC_SAT {cdl['sat']}")
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def write_otio(cfg: Config, state: DayState, path: Path) -> Path:
    """OTIO timeline: one video track of dailies with full DIT metadata on each clip."""
    tl = otio.schema.Timeline(name=f"{cfg.code}_{cfg.day}_dailies")
    tl.metadata["offline_dit"] = {"project": cfg.project, "day": cfg.day, "created": now()}
    track = otio.schema.Track(name="V1", kind=otio.schema.TrackKind.Video)
    tl.tracks.append(track)
    for c in _ordered(state):
        _, _, tr = _tc_range(c)
        target = c.get("daily") or c.get("primary_path")
        ref = otio.schema.ExternalReference(target_url=Path(target).resolve().as_uri(), available_range=tr)
        clip = otio.schema.Clip(name=_name(c, cfg), media_reference=ref, source_range=tr)
        clip.metadata["offline_dit"] = {
            "roll": c["roll"], "camera": c["camera"], "scene": c.get("scene", ""), "take": c.get("take", ""),
            "original_file": c["file"], "xxh64": c.get("hash", ""), "alerts": c.get("alerts", []),
            "color": c.get("daily_color"), "primary_copy": c.get("primary_path"),
        }
        track.append(clip)
    otio.adapters.write_to_file(tl, str(path))
    return path


def write_csv(cfg: Config, state: DayState, path: Path) -> Path:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["clip", "editorial_name", "roll", "camera", "scene", "take", "timecode", "duration",
                    "codec", "resolution", "fps", "xxh64", "daily", "alerts"])
        for c in _ordered(state):
            m = c["metadata"]
            w.writerow([c["id"], _name(c, cfg), c["roll"], c["camera"], c.get("scene", ""), c.get("take", ""),
                        m.get("timecode", ""), m.get("duration", ""), m.get("codec", ""), m.get("resolution", ""),
                        m.get("fps", ""), c.get("hash", ""), c.get("daily", ""), "; ".join(c.get("alerts", []))])
    return path


def write_pdf(cfg: Config, state: DayState, path: Path, notes: str = "") -> Path:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    ss = getSampleStyleSheet()
    small = ss["BodyText"].clone("small", fontSize=7.5, leading=9)
    doc = SimpleDocTemplate(str(path), pagesize=landscape(letter), leftMargin=1.2 * cm, rightMargin=1.2 * cm,
                            topMargin=1.2 * cm, bottomMargin=1.2 * cm, title=f"Camera report {cfg.code} {cfg.day}")
    st = [Paragraph(f"Camera report · {cfg.project} · {cfg.day}", ss["Title"]),
          Paragraph(f"Generated offline by Offline DIT on {now()}", ss["Normal"]), Spacer(1, 6)]
    if notes:
        st += [Paragraph("<b>DIT summary</b>", ss["Heading3"]), Paragraph(notes.replace("\n", "<br/>"), ss["Normal"]), Spacer(1, 6)]

    def table(rows, widths):
        t = Table([[Paragraph(str(x), small) for x in r] for r in rows], colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.3, colors.grey),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e7eef7")),
                               ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        return t

    rolls = [["Roll", "Camera", "Files", "Size (GB)"] + [d.name for d in cfg.destinations] + ["Safe to format"]]
    for r in sorted(state.rolls.values(), key=lambda r: r["roll"]):
        cells = []
        for d in cfg.destinations:
            cp = r["copies"].get(d.name)
            cells.append("verified" if cp and cp["verified"] else ("FAILED" if cp else "pending"))
        status = card_status(r["roll"], cfg, state)
        rolls.append([r["roll"], r["camera"], r["files"], f"{r['bytes']/1e9:.2f}", *cells,
                      "YES" if status["safe_to_format"] else f"NO: {status['reason']}"])
    st += [Paragraph("<b>Rolls and backups</b>", ss["Heading3"]),
           table(rolls, [1.6 * cm, 1.6 * cm, 1.2 * cm, 1.8 * cm] + [2.6 * cm] * len(cfg.destinations) + [max(4.0, 25.5 - 6.2 - 2.6 * len(cfg.destinations)) * cm]), Spacer(1, 6)]

    clips = [["Name", "Roll", "Scene", "Take", "Start TC", "Dur (s)", "Codec", "Res", "FPS", "xxh64", "Alerts"]]
    for c in _ordered(state):
        m = c["metadata"]
        clips.append([_name(c, cfg), c["roll"], c.get("scene", ""), c.get("take", ""), m.get("timecode", ""),
                      m.get("duration", ""), m.get("codec", ""), m.get("resolution", ""), m.get("fps", ""),
                      c.get("hash", ""), "; ".join(c.get("alerts", [])) or "OK"])
    st += [Paragraph("<b>Clips</b>", ss["Heading3"]),
           table(clips, [4.8 * cm, 1.2 * cm, 1.3 * cm, 1.2 * cm, 2.1 * cm, 1.3 * cm, 1.5 * cm, 2.0 * cm, 1.6 * cm, 2.8 * cm, 5.7 * cm])]

    comp = state.data.get("comparison")
    if comp:
        miss = ", ".join(f"{e['roll']} esc {e['scene']} T{e['take']}" for e in comp["missing_takes"]) or "none"
        st += [Spacer(1, 6), Paragraph("<b>Call sheet vs shot</b>", ss["Heading3"]),
               Paragraph(f"Expected takes: {comp['expected_takes']} · Received clips: {comp['received_clips']}<br/>"
                         f"Missing rolls: {', '.join(comp['missing_rolls']) or 'none'}<br/>"
                         f"Missing takes: {miss}<br/>"
                         f"Unassigned clips: {len(comp['unassigned_clips'])}", ss["Normal"])]
    doc.build(st)
    return path


def build_reports(cfg: Config, state: DayState, notes: str = "") -> dict:
    out = cfg.day_dir / "reports"
    out.mkdir(parents=True, exist_ok=True)
    base = f"{cfg.code}_{cfg.day}"
    files = {
        "camera_report_pdf": write_pdf(cfg, state, out / f"{base}_camera_report.pdf", notes),
        "ale": write_ale(cfg, state, out / f"{base}.ale"),
        "edl": write_edl(cfg, state, out / f"{base}.edl"),
        "otio": write_otio(cfg, state, out / f"{base}.otio"),
        "csv": write_csv(cfg, state, out / f"{base}_clips.csv"),
    }
    state.log("reports", f"Reports written to {out}")
    state.save()
    return {k: str(v) for k, v in files.items()}


def package_delivery(cfg: Config, state: DayState) -> dict:
    """Copy dailies + reports to the delivery folder (e.g. a Drive-synced folder) for editorial."""
    if not cfg.delivery_dir:
        raise ValueError("No delivery_dir in config")
    dest = cfg.delivery_dir / cfg.code / cfg.day
    copied = []
    for sub in ("dailies", "reports"):
        src = cfg.day_dir / sub
        if src.exists():
            for f in sorted(src.iterdir()):
                (dest / sub).mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dest / sub / f.name)
                copied.append(str(dest / sub / f.name))
    state.log("delivery", f"{len(copied)} files delivered to {dest}")
    state.save()
    return {"delivered_to": str(dest), "files": copied}

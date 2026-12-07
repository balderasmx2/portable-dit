"""The whole card in one call, in the fixed order. Built so a local model only has to run one
command and explain the JSON, instead of chaining a dozen steps itself."""

from __future__ import annotations

import csv
from pathlib import Path

from . import __version__, analyze, dailies, ingest, reports, slate
from .config import Config
from .state import DayState


def _read_expected(path: str | Path) -> list[dict]:
    with open(Path(path).expanduser(), newline="", encoding="utf-8") as f:
        return [dict(r, circled=str(r.get("circled", "")).strip().lower() in ("1", "true", "yes", "si", "sí", "y"))
                for r in csv.DictReader(f)]


def run_card(source: str | Path, roll: str, cfg: Config, state: DayState,
             expected_csv: str | Path | None = None, notes: str = "") -> dict:
    roll = roll.upper()
    steps, out = [], {"tool": f"offline-dit {__version__}", "roll": roll, "card": str(source)}

    def step(name, fn):
        try:
            result = fn()
            steps.append({"step": name, "ok": True})
            return result
        except Exception as e:  # stop the chain: never continue past a failed step
            steps.append({"step": name, "ok": False, "error": f"{type(e).__name__}: {e}"})
            raise

    try:
        scan = step("1 validate card", lambda: ingest.scan_card(source, cfg))
        if scan["unreadable"]:
            raise RuntimeError(f"unreadable files on card: {scan['unreadable']}")
        if not all(d["enough_space"] for d in scan["destinations"]):
            raise RuntimeError("not enough space on a destination")
        off = step("2 offload + verify primary (xxh64, ASC MHL)", lambda: ingest.offload(source, roll, cfg, state))
        if not off["primary"]["verified"]:
            raise RuntimeError(f"primary copy failed verification: {off['primary']['mismatches']}")
        ana = step("3 analyze clips", lambda: analyze.analyze_roll(roll, cfg, state))

        def read_slates():
            res = {}
            for c in state.clips_for_roll(roll):
                if not c.get("metadata", {}).get("codec"):
                    continue
                r = slate.extract_slate_frames(c["id"], cfg, state)
                p = r.get("parsed")
                if p and p.get("roll", roll) == roll:
                    analyze.assign([{"clip": c["id"], "scene": p["scene"], "take": p["take"], "source": "slate-ocr"}], state, cfg)
                    res[c["id"]] = {"scene": p["scene"], "take": p["take"], "from": "slate"}
                else:
                    res[c["id"]] = {"needs_review": True, "frames": r["frames"][:2], "ocr_text": r["ocr_text"][:120]}
            return res
        slates = step("4 read slates and name clips", read_slates)
        dl = step("5 dailies (show LUT + scene CDL + burn-ins)", lambda: dailies.make_dailies(cfg, state, roll, overwrite=True))
        if dl["failed"]:
            raise RuntimeError(f"dailies failed: {dl['failed']}")
        step("6 backups + verify against card hashes", lambda: ingest.backup(roll, cfg, state))
        status = step("7 safe-to-format check", lambda: ingest.card_status(roll, cfg, state))
        comp = None
        if expected_csv:
            step("8 load call sheet takes", lambda: analyze.set_expected(_read_expected(expected_csv), state))
        if state.data.get("expected"):
            comp = step("8 compare with call sheet", lambda: analyze.compare(state))
        summary = notes or _auto_notes(roll, ana, status, comp, slates)
        rep = step("9 reports (PDF, ALE, EDL, OTIO, CSV)", lambda: reports.build_reports(cfg, state, summary))
    except Exception:
        out.update({"ok": False, "steps": steps, "safe_to_format": False,
                    "reason": "stopped at a failed step; see steps", "state": str(state.path)})
        return out

    out.update({
        "ok": True, "steps": steps,
        "safe_to_format": status["safe_to_format"], "reason": status["reason"],
        "clips": [{"clip": c["clip"], "alerts": c["alerts"]} for c in ana["clips"]],
        "slates": slates,
        "call_sheet": None if not comp else {
            "missing_rolls": comp["missing_rolls"],
            "missing_takes_this_roll": [e for e in comp["missing_takes"] if e["roll"] == roll],
            "extra_clips": comp["extra_clips"], "unassigned_clips": comp["unassigned_clips"]},
        "outputs": {"dailies": dl["folder"], **rep, "copies": [str(d.path / roll) for d in cfg.destinations],
                    "state": str(state.path)},
    })
    return out


def _auto_notes(roll, ana, status, comp, slates) -> str:
    alerts = [f"{Path(c['clip']).name}: {'; '.join(c['alerts'])}" for c in ana["clips"] if c["alerts"]]
    review = [Path(k).name for k, v in slates.items() if v.get("needs_review")]
    lines = [f"Roll {roll}: {len(ana['clips'])} clips offloaded and verified.",
             f"Safe to format: {'YES' if status['safe_to_format'] else 'NO'} ({status['reason']}).",
             "Alerts: " + (" | ".join(alerts) if alerts else "none.")]
    if review:
        lines.append("Slates to check by hand: " + ", ".join(review))
    if comp:
        mt = [f"{e['roll']} sc{e['scene']} T{e['take']}" for e in comp["missing_takes"]]
        lines.append("Missing takes: " + (", ".join(mt) if mt else "none") + "; missing rolls: " + (", ".join(comp["missing_rolls"]) or "none"))
    return "\n".join(lines)

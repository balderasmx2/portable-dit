"""MCP server: exposes the DIT tools to Perplexity Portable Computer (stdio transport).

Each tool does one deterministic step. The agent decides the order, reads the
call sheet, handles failures and talks to the crew through its own connectors.
Writes go only to the destinations and workdir named in the project config.
"""

from __future__ import annotations

import json
import shutil

from mcp.server.mcpserver import MCPServer

from . import analyze, dailies, ingest, reports, slate, workflow
from .config import load_config
from .state import DayState

INSTRUCTIONS = """You are the DIT assistant for this production, running fully offline on this workstation.
Fixed order for every card: scan_card (validate) -> offload_card (copy + checksum + verify on the primary)
-> analyze_roll (metadata, format, dropped frames) -> make_dailies -> backup_roll (remaining copies).
Never tell anyone a card is safe to format unless card_status says safe_to_format is true.
Read the call sheet / script supervisor report yourself and load it with set_expected_takes,
then use compare_call_sheet. Use extract_slate_frames to read slates and assign_clips to name clips.
Camera originals are never renamed or modified."""

mcp = MCPServer("offline-dit", instructions=INSTRUCTIONS)


def _ctx():
    cfg = load_config()
    return cfg, DayState(cfg)


@mcp.tool()
def project_info() -> dict:
    """Project setup: cameras, naming convention, destinations with free space, and progress so far."""
    cfg, st = _ctx()
    return {
        "project": cfg.project, "code": cfg.code, "day": cfg.day, "naming": cfg.naming,
        "cameras": {k: vars(v) for k, v in cfg.cameras.items()},
        "destinations": [{"name": d.name, "path": str(d.path), "primary": d is cfg.primary,
                          "free_gb": round(shutil.disk_usage(d.path).free / 1e9, 1) if d.path.exists() else None}
                         for d in cfg.destinations],
        "rolls_done": sorted(st.rolls), "clips": len(st.clips), "workdir": str(cfg.day_dir),
    }


@mcp.tool()
def run_card(source: str, roll: str, expected_csv: str = "", notes: str = "") -> dict:
    """Do the whole card in the fixed order (validate, offload+verify, analyze, slates, dailies, backups,
    safe-to-format, call sheet compare, reports) and return one summary. Prefer this over the single steps."""
    cfg, st = _ctx()
    return workflow.run_card(source, roll, cfg, st, expected_csv or None, notes)


@mcp.tool()
def scan_card(source: str) -> dict:
    """Step 1. Validate a card folder: list and probe clips, flag unreadable files, check destination space."""
    cfg, _ = _ctx()
    return ingest.scan_card(source, cfg)


@mcp.tool()
def offload_card(source: str, roll: str) -> dict:
    """Step 2. Copy the card to the primary destination with xxh64 checksums and verify it with ASC MHL."""
    cfg, st = _ctx()
    return ingest.offload(source, roll, cfg, st)


@mcp.tool()
def analyze_roll(roll: str, check_timing: bool = True) -> dict:
    """Step 3. Metadata per clip, checks against the camera setup, missing timecode, dropped/duplicated frames."""
    cfg, st = _ctx()
    return analyze.analyze_roll(roll, cfg, st, check_timing)


@mcp.tool()
def make_dailies(roll: str = "", overwrite: bool = False) -> dict:
    """Step 4. Render H.264 dailies with the show LUT, per-scene CDL and burn-ins. Empty roll = all rolls."""
    cfg, st = _ctx()
    return dailies.make_dailies(cfg, st, roll or None, overwrite)


@mcp.tool()
def backup_roll(roll: str) -> dict:
    """Step 5. Copy the verified primary to every backup destination and verify against the source hashes."""
    cfg, st = _ctx()
    return ingest.backup(roll, cfg, st)


@mcp.tool()
def card_status(roll: str) -> dict:
    """Is this card safe to format? True only when every destination holds a verified copy."""
    cfg, st = _ctx()
    return ingest.card_status(roll, cfg, st)


@mcp.tool()
def set_expected_takes(rows: list[dict]) -> dict:
    """Load what the call sheet / script report says was shot. rows: [{roll, scene, take, camera, circled, note}]."""
    cfg, st = _ctx()
    return analyze.set_expected(rows, st)


@mcp.tool()
def compare_call_sheet() -> dict:
    """Compare expected takes with what was received: missing rolls/takes, extra and unassigned clips, format alerts."""
    cfg, st = _ctx()
    return analyze.compare(st)


@mcp.tool()
def extract_slate_frames(clip_id: str) -> dict:
    """Save the first seconds of a clip as stills (plus local OCR text if tesseract is installed) to read the slate."""
    cfg, st = _ctx()
    return slate.extract_slate_frames(clip_id, cfg, st)


@mcp.tool()
def assign_clips(assignments: list[dict]) -> dict:
    """Set scene/take for clips: [{clip, scene, take, source}]. Builds editorial names; originals keep theirs."""
    cfg, st = _ctx()
    return analyze.assign(assignments, st, cfg)


@mcp.tool()
def list_clips(roll: str = "") -> list[dict]:
    """Clips recorded so far with scene, take, hash, daily and alerts. Empty roll = all."""
    cfg, st = _ctx()
    return [{k: c.get(k) for k in ("id", "roll", "camera", "scene", "take", "editorial_name", "hash", "daily", "alerts")}
            | {"timecode": c.get("metadata", {}).get("timecode"), "duration": c.get("metadata", {}).get("duration")}
            for c in st.clips.values() if not roll or c["roll"] == roll.upper()]


@mcp.tool()
def build_reports(notes: str = "") -> dict:
    """Write the camera report PDF (with your summary in notes), ALE, CMX3600 EDL, OTIO timeline and CSV."""
    cfg, st = _ctx()
    return reports.build_reports(cfg, st, notes)


@mcp.tool()
def package_delivery() -> dict:
    """Copy dailies and reports to the delivery folder for editorial (e.g. a Drive-synced folder)."""
    cfg, st = _ctx()
    return reports.package_delivery(cfg, st)


@mcp.tool()
def day_log(last: int = 30) -> list[dict]:
    """The audit trail of everything done today, newest last."""
    _, st = _ctx()
    return st.data["events"][-last:]


def main() -> None:
    mcp.run("stdio")


if __name__ == "__main__":
    main()

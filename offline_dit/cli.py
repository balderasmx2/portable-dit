"""Command line for running the same steps without the agent (testing and fallback)."""

from __future__ import annotations

import argparse
import json
import os

import shutil
from pathlib import Path

from . import analyze, dailies, ingest, reports, slate, workflow
from .config import load_config
from .state import DayState


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="offline-dit")
    ap.add_argument("-c", "--config", default=os.environ.get("OFFLINE_DIT_CONFIG"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan"); s.add_argument("source")
    s = sub.add_parser("offload"); s.add_argument("source"); s.add_argument("roll")
    s = sub.add_parser("analyze"); s.add_argument("roll")
    s = sub.add_parser("dailies"); s.add_argument("roll", nargs="?")
    s = sub.add_parser("backup"); s.add_argument("roll")
    s = sub.add_parser("status"); s.add_argument("roll")
    s = sub.add_parser("expected"); s.add_argument("csv")
    sub.add_parser("compare")
    s = sub.add_parser("assign"); s.add_argument("clip"); s.add_argument("scene"); s.add_argument("take")
    s = sub.add_parser("reports"); s.add_argument("--notes", default="")
    sub.add_parser("deliver")
    sub.add_parser("project")
    s = sub.add_parser("slate"); s.add_argument("clip")
    s = sub.add_parser("clips"); s.add_argument("roll", nargs="?", default="")
    s = sub.add_parser("log"); s.add_argument("--last", type=int, default=30)
    s = sub.add_parser("init", help="copy the example project (config, LUTs, CDLs) into a folder"); s.add_argument("folder")
    s = sub.add_parser("all", help="scan+offload+analyze+dailies+backup for one card"); s.add_argument("source"); s.add_argument("roll")
    s = sub.add_parser("day", help="THE command: whole card in the fixed order, slates, call sheet, reports")
    s.add_argument("source"); s.add_argument("roll"); s.add_argument("--expected", default=None); s.add_argument("--notes", default="")
    a = ap.parse_args(argv)
    if a.config:
        os.environ["OFFLINE_DIT_CONFIG"] = str(Path(a.config).expanduser().resolve())
    if a.cmd == "init":
        src = Path(__file__).resolve().parent.parent / "examples"
        dst = Path(a.folder).expanduser()
        shutil.copytree(src, dst, dirs_exist_ok=False)
        print(json.dumps({"created": str(dst), "config": str(dst / "project.yaml"),
                          "next": "edit project.yaml: destinations, cameras, LUTs, delivery_dir"}, indent=2))
        return
    cfg = load_config(a.config)
    st = DayState(cfg)
    if a.cmd == "scan":
        r = ingest.scan_card(a.source, cfg)
    elif a.cmd == "offload":
        r = ingest.offload(a.source, a.roll, cfg, st)
    elif a.cmd == "analyze":
        r = analyze.analyze_roll(a.roll, cfg, st)
    elif a.cmd == "dailies":
        r = dailies.make_dailies(cfg, st, a.roll)
    elif a.cmd == "backup":
        r = ingest.backup(a.roll, cfg, st)
    elif a.cmd == "status":
        r = ingest.card_status(a.roll, cfg, st)
    elif a.cmd == "expected":
        import csv
        with open(a.csv, newline="", encoding="utf-8") as f:
            rows = [dict(r, circled=str(r.get("circled", "")).lower() in ("1", "true", "yes", "si", "sí")) for r in csv.DictReader(f)]
        r = analyze.set_expected(rows, st)
    elif a.cmd == "compare":
        r = analyze.compare(st)
    elif a.cmd == "assign":
        r = analyze.assign([{"clip": a.clip, "scene": a.scene, "take": a.take, "source": "cli"}], st, cfg)
    elif a.cmd == "reports":
        r = reports.build_reports(cfg, st, a.notes)
    elif a.cmd == "deliver":
        r = reports.package_delivery(cfg, st)
    elif a.cmd == "project":
        from .server import project_info
        r = project_info()
    elif a.cmd == "slate":
        r = slate.extract_slate_frames(a.clip, cfg, st)
    elif a.cmd == "clips":
        from .server import list_clips
        r = list_clips(a.roll)
    elif a.cmd == "log":
        r = st.data["events"][-a.last:]
    elif a.cmd == "day":
        r = workflow.run_card(a.source, a.roll, cfg, st, a.expected, a.notes)
    elif a.cmd == "all":
        r = {"scan": ingest.scan_card(a.source, cfg)}
        r["offload"] = ingest.offload(a.source, a.roll, cfg, st)
        r["analyze"] = analyze.analyze_roll(a.roll, cfg, st)
        r["dailies"] = dailies.make_dailies(cfg, st, a.roll)
        r["backup"] = ingest.backup(a.roll, cfg, st)
    print(json.dumps(r, indent=2, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()

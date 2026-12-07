"""End-to-end test on generated cards: offload, verify, analyze, dailies, backup, compare, reports."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from offline_dit import analyze, dailies, ingest, reports
from offline_dit.color import CDL, bake, read_cdl, read_cube, write_cdl
from offline_dit.config import load_config
from offline_dit.state import DayState

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    d = tmp_path_factory.mktemp("proj")
    shutil.copytree(ROOT / "examples", d, dirs_exist_ok=True)
    subprocess.run(["bash", str(ROOT / "scripts/make_test_cards.sh"), str(d / "cards"), "2", "640x360"], check=True)
    y = (d / "project.yaml").read_text().replace("1920x1080", "640x360")
    (d / "project.yaml").write_text(y)
    cfg = load_config(d / "project.yaml")
    return d, cfg


def test_full_day(project):
    d, cfg = project
    st = DayState(cfg)
    scan = ingest.scan_card(d / "cards/A008", cfg)
    assert scan["roll_guess"] == "A008" and not scan["unreadable"]

    off = ingest.offload(d / "cards/A008", "A008", cfg, st)
    assert off["primary"]["verified"]
    assert not ingest.card_status("A008", cfg, st)["safe_to_format"]

    res = analyze.analyze_roll("A008", cfg, st)
    alerts = {c["clip"]: c["alerts"] for c in res["clips"]}
    assert any("dropped" in a for a in alerts["A008/Clips/A008C002_261207_R1AB.mov"])
    assert alerts["A008/Clips/A008C001_261207_R1AB.mov"] == []

    analyze.assign([{"clip": "A008C001_261207_R1AB", "scene": "13", "take": "1"},
                    {"clip": "A008C002_261207_R1AB", "scene": "13", "take": "2"}], st, cfg)
    out = dailies.make_dailies(cfg, st, "A008")
    assert not out["failed"]
    assert (cfg.day_dir / "dailies/LUM_D02_A008_ESC13_T01.mp4").exists()

    b = ingest.backup("A008", cfg, st)
    assert all(c["verified"] for c in b["copies"])
    # every folder in the test lives on one disk: verified, but NOT independent backups
    assert not b["safe_to_format"] and "same disk" in b["reason"]
    cfg.require_separate_drives = False
    assert ingest.card_status("A008", cfg, st)["safe_to_format"]
    cfg.require_separate_drives = True

    analyze.set_expected([{"roll": "A008", "scene": "13", "take": "1"}, {"roll": "A008", "scene": "13", "take": "2"},
                          {"roll": "A008", "scene": "13", "take": "3", "circled": True},
                          {"roll": "A007", "scene": "12", "take": "1"}], st)
    cmp = analyze.compare(st)
    assert cmp["missing_rolls"] == ["A007"]
    assert [e["take"] for e in cmp["missing_takes"]] == ["3"]
    assert cmp["unassigned_clips"] == ["A008/Clips/A008C003_261207_R1AB.mov"]

    files = reports.build_reports(cfg, st, "test")
    for f in files.values():
        assert Path(f).stat().st_size > 0
    assert "LUM_D02_A008_ESC13_T01" in Path(files["ale"]).read_text()
    assert json.loads(Path(files["otio"]).read_text())["OTIO_SCHEMA"].startswith("Timeline")


def test_corrupted_copy_is_caught(project):
    d, cfg = project
    st = DayState(cfg)
    if "A008" not in st.rolls:
        pytest.skip("needs test_full_day")
    target = Path(st.clips["A008/Clips/A008C003_261207_R1AB.mov"]["primary_path"])
    data = bytearray(target.read_bytes())
    data[len(data) // 2] ^= 0xFF
    target.write_bytes(data)
    # A fresh MHL generation on a modified file must not match the card hash.
    with pytest.raises(RuntimeError):
        ingest._mhl_hashes(target.parent.parent)


def test_cdl_roundtrip_and_bake(tmp_path):
    cdl = CDL(slope=(1.1, 1.0, 0.9), offset=(0.01, 0, -0.01), power=(1.0, 1.0, 1.1), sat=0.9, id="T")
    p = write_cdl(cdl, tmp_path / "t.cdl")
    back = read_cdl(p)
    assert back.slope == pytest.approx(cdl.slope) and back.sat == pytest.approx(0.9)
    cube = bake(back, ROOT / "examples/luts/LUM_Show_LogC4_v2.cube", tmp_path / "b.cube", size=17)
    assert read_cube(cube).shape == (17, 17, 17, 3)


def test_one_command_day(tmp_path):
    from offline_dit import workflow
    from offline_dit.slate import parse_slate
    assert parse_slate("ROLL A008\nSCENE 13\nTAKE 02") == {"roll": "A008", "scene": "13", "take": "2"}
    assert parse_slate("nothing here") is None
    shutil.copytree(ROOT / "examples", tmp_path, dirs_exist_ok=True)
    subprocess.run(["bash", str(ROOT / "scripts/make_test_cards.sh"), str(tmp_path / "cards"), "2", "640x360"], check=True)
    y = (tmp_path / "project.yaml").read_text().replace("1920x1080", "640x360")
    (tmp_path / "project.yaml").write_text(y)
    cfg = load_config(tmp_path / "project.yaml")
    st = DayState(cfg)
    r = workflow.run_card(tmp_path / "cards/A008", "A008", cfg, st, tmp_path / "expected_day02.csv")
    assert r["ok"], r["steps"]
    assert r["safe_to_format"] is False and "same disk" in r["reason"]
    assert any("dropped" in a for c in r["clips"] for a in c["alerts"])
    assert Path(r["outputs"]["camera_report_pdf"]).exists()
    if shutil.which("tesseract"):
        assert all(v.get("from") == "slate" for v in r["slates"].values()), r["slates"]

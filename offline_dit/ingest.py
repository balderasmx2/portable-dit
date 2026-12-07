"""Card offload in a fixed order: validate -> copy + checksum -> verify (ASC MHL) -> backups.

Camera originals are never modified or renamed. The source card is only read.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import xxhash

from . import probe as P
from .config import Config, Destination
from .state import DayState, now

CHUNK = 8 * 1024 * 1024
SKIP_DIRS = {"ascmhl", ".Spotlight-V100", ".Trashes", ".fseventsd", "System Volume Information"}


def _ascmhl_bin() -> str:
    cand = Path(sys.executable).with_name("ascmhl")
    return str(cand) if cand.exists() else (shutil.which("ascmhl") or "ascmhl")


def card_files(source: Path) -> list[Path]:
    files = []
    for root, dirs, names in os.walk(source):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for n in names:
            if not n.startswith("."):
                files.append(Path(root) / n)
    return sorted(files)


def scan_card(source: str | Path, cfg: Config) -> dict:
    """Step 1, validate: list files, probe every clip, check free space on destinations."""
    source = Path(source).expanduser()
    if not source.is_dir():
        raise FileNotFoundError(f"Card folder not found: {source}")
    files = card_files(source)
    total = sum(f.stat().st_size for f in files)
    clips, problems = [], []
    for f in files:
        if not P.is_media(f):
            continue
        try:
            m = P.probe(f)
            clips.append({"file": str(f.relative_to(source)), "codec": m.get("codec", ""),
                          "resolution": m.get("resolution", ""), "fps": m.get("fps", ""),
                          "duration": m["duration"], "timecode": m["timecode"]})
        except Exception as e:  # unreadable clip: report, never hide
            problems.append({"file": str(f.relative_to(source)), "error": str(e)})
    space = []
    for d in cfg.destinations:
        d.path.mkdir(parents=True, exist_ok=True)
        free = shutil.disk_usage(d.path).free
        space.append({"destination": d.name, "path": str(d.path), "free_bytes": free,
                      "enough_space": free > total * 1.02})
    roll_guess = _guess_roll(source)
    return {"source": str(source), "roll_guess": roll_guess, "files": len(files),
            "total_bytes": total, "clips": clips, "unreadable": problems, "destinations": space}


def _guess_roll(source: Path) -> str:
    m = re.match(r"^([A-Z])(\d{3})", source.name.upper())
    return m.group(0) if m else source.name.upper()


def _copy_hash(src: Path, dst: Path) -> str:
    """Copy one file and return the xxh64 of the bytes read from the source."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    h = xxhash.xxh64()
    tmp = dst.with_name(dst.name + ".part")
    with open(src, "rb") as fi, open(tmp, "wb") as fo:
        while chunk := fi.read(CHUNK):
            h.update(chunk)
            fo.write(chunk)
        fo.flush()
        os.fsync(fo.fileno())
    tmp.replace(dst)
    shutil.copystat(src, dst)
    return h.hexdigest()


def _mhl_hashes(root: Path) -> dict[str, str]:
    """Run `ascmhl create` on a copied roll and return {relative path: xxh64} from the new manifest."""
    cmd = [_ascmhl_bin(), "create", str(root), "-h", "xxh64", "--author_role", "DIT",
           "--author_name", "Offline DIT", "--comment", "Offline DIT offload verification"]
    out = subprocess.run(cmd, capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError(f"ascmhl failed: {out.stderr.strip() or out.stdout.strip()}")
    manifests = sorted((root / "ascmhl").glob("*.mhl"))
    if not manifests:
        raise RuntimeError("ascmhl wrote no manifest")
    tree = ET.parse(manifests[-1])
    hashes = {}
    for el in tree.iter():
        if el.tag.endswith("hash"):
            p = next((c.text for c in el if c.tag.endswith("path")), None)
            x = next((c.text for c in el if c.tag.endswith("xxh64")), None)
            if p and x:
                hashes[p] = x.lower()
    return hashes


def _copy_roll(src_root: Path, files: list[Path], dest: Destination, roll: str,
               source_hashes: dict[str, str] | None) -> tuple[dict[str, str], dict]:
    """Copy files to dest/roll, then verify each copy with ASC MHL against the source hashes."""
    dst_root = dest.path / roll
    hashes = {}
    for f in files:
        rel = f.relative_to(src_root).as_posix()
        hashes[rel] = _copy_hash(f, dst_root / rel)
    reference = source_hashes or hashes
    mhl = _mhl_hashes(dst_root)
    mismatches = [rel for rel, h in reference.items() if mhl.get(rel) != h]
    return hashes, {"destination": dest.name, "path": str(dst_root), "verified": not mismatches,
                    "mismatches": mismatches, "time": now()}


def offload(source: str | Path, roll: str, cfg: Config, state: DayState) -> dict:
    """Step 2-3: copy the card to the PRIMARY destination and verify it.

    Source hashes are computed while reading the card, then compared with an
    independent read-back of the copy (ASC MHL). One retry on mismatch.
    """
    source = Path(source).expanduser()
    roll = roll.upper()
    files = card_files(source)
    if not files:
        raise ValueError(f"No files on card {source}")
    state.log("offload_start", f"Offload {roll} from {source} to {cfg.primary.name}", roll=roll)
    hashes, result = _copy_roll(source, files, cfg.primary, roll, None)
    # The copy hash is computed from the source bytes; ascmhl rereads the copy.
    if not result["verified"]:
        state.log("retry", f"{roll}: {len(result['mismatches'])} mismatches, copying again", roll=roll)
        bad = [source / m for m in result["mismatches"]]
        for f in bad:
            rel = f.relative_to(source).as_posix()
            hashes[rel] = _copy_hash(f, cfg.primary.path / roll / rel)
        try:
            _, result = _copy_roll(source, [], cfg.primary, roll, hashes)
        except RuntimeError as e:
            result = {**result, "verified": False, "error": str(e)}
    cam = cfg.camera_for_roll(roll)
    state.rolls[roll] = {
        "roll": roll, "camera": cam.letter if cam else roll[:1], "source": str(source),
        "files": len(files), "bytes": sum(f.stat().st_size for f in files),
        "source_hashes": hashes, "copies": {cfg.primary.name: result},
        "offloaded_at": now(),
    }
    for f in files:
        if not P.is_media(f):
            continue
        rel = f.relative_to(source).as_posix()
        cid = f"{roll}/{rel}"
        state.clips.setdefault(cid, {"id": cid, "roll": roll, "file": rel, "name": f.stem,
                                     "camera": state.rolls[roll]["camera"], "scene": "", "take": "",
                                     "metadata": {}, "alerts": []})
        state.clips[cid]["hash"] = hashes[rel]
        state.clips[cid]["primary_path"] = str(cfg.primary.path / roll / rel)
    kind = "offload_ok" if result["verified"] else "offload_failed"
    state.log(kind, f"{roll}: {len(files)} files to {cfg.primary.name}, verified={result['verified']}", roll=roll)
    state.save()
    return {"roll": roll, "files": len(files), "primary": result, "safe_to_format": False,
            "next": "analyze_roll, then make_dailies, then backup_roll"}


def backup(roll: str, cfg: Config, state: DayState) -> dict:
    """Last step: copy the verified primary to every backup destination and verify against the SOURCE hashes."""
    roll = roll.upper()
    info = state.rolls.get(roll)
    if not info:
        raise ValueError(f"Roll {roll} has not been offloaded")
    if not info["copies"].get(cfg.primary.name, {}).get("verified"):
        raise RuntimeError(f"Primary copy of {roll} is not verified; refusing to back it up")
    src_root = cfg.primary.path / roll
    files = [src_root / rel for rel in info["source_hashes"]]
    results = []
    for dest in cfg.backups:
        _, res = _copy_roll(src_root, files, dest, roll, info["source_hashes"])
        info["copies"][dest.name] = res
        results.append(res)
        state.log("backup_ok" if res["verified"] else "backup_failed",
                  f"{roll} -> {dest.name}: verified={res['verified']}", roll=roll)
    state.save()
    return {"roll": roll, "copies": results, **card_status(roll, cfg, state)}


def _device(path: Path) -> int | None:
    """Filesystem id of the nearest existing parent (copies on one device are not independent backups)."""
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return p.stat().st_dev
    except OSError:
        return None


def card_status(roll: str, cfg: Config, state: DayState) -> dict:
    """A card is safe to format only when every destination holds a verified copy
    and (unless require_separate_drives is off) the copies sit on separate disks, none of them the card."""
    roll = roll.upper()
    info = state.rolls.get(roll)
    if not info:
        return {"roll": roll, "safe_to_format": False, "reason": "not offloaded"}
    missing = [d.name for d in cfg.destinations if not info["copies"].get(d.name, {}).get("verified")]
    problems = []
    if missing:
        problems.append("missing verified copies: " + ", ".join(missing))
    if cfg.require_separate_drives:
        groups: dict[int, list[str]] = {}
        src_dev = _device(Path(info["source"]))
        if src_dev is not None:
            groups[src_dev] = ["the card"]
        for d in cfg.destinations:
            dev = _device(d.path)
            if dev is not None:
                groups.setdefault(dev, []).append(d.name)
        for names in groups.values():
            if len(names) > 1:
                problems.append("on the same disk: " + ", ".join(names))
    return {"roll": roll, "safe_to_format": not problems, "missing_verified_copies": missing,
            "reason": "; ".join(problems) or "all copies verified on separate disks"}

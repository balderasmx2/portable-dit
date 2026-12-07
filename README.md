# offline-dit

Offline DIT agent for film sets: verified offloads (xxHash + ASC MHL), dailies, camera reports, call sheet vs shot checks and OTIO editorial handoff, planned and run by Perplexity locally on a portable Dell GB10. No cloud.

**A pocket DIT for sets that don't have one**, and an assistant to the DIT on bigger productions. Image judgment and the work with the DP stay human; the agent takes the repetitive, error-prone part and makes sure nothing is lost.

Built for the Dell Pro Precision Ambassador hackathon *Build with Perplexity* (Dell Technologies, NVIDIA, Perplexity).

## What it does

| Step | What happens | Standard / tool |
|---|---|---|
| Validate | Lists and probes every clip on the card, flags unreadable files, checks free space on every destination | ffprobe |
| Offload | Copies the card to the primary drive, hashing the card bytes as they are read, then verifies the copy by an independent read-back | xxHash64, ASC MHL |
| Analyze | Codec, resolution and fps against the camera setup; missing timecode; dropped or duplicated frames (detected, never "fixed") | ffprobe |
| Naming | Reads slates from the first seconds of each clip and assigns scene/take; builds editorial names from the project convention. Originals are never renamed | local model / OCR |
| Dailies | H.264 dailies with the show LUT and the per-scene CDL baked into one 3D LUT, plus timecode, roll, scene and take burn-ins | ASC CDL, .cube, ffmpeg |
| Backup | Copies the verified primary to every backup drive and verifies each copy against the **card** hashes | ASC MHL |
| Safe to format | A card is reported safe only when every destination holds a verified copy and the copies sit on separate disks, none of them the card (`require_separate_drives`) | |
| Call sheet vs shot | Compares what the call sheet / script report says was shot with what arrived: missing rolls, missing (circled) takes, extra and unassigned clips | |
| Handoff | Camera report PDF, Avid ALE, CMX3600 EDL (with ASC_SOP/SAT), OTIO timeline, CSV; copies dailies + reports to a delivery folder | OTIO, ALE, EDL |

The order is fixed: validate, checksum, verify, metadata, dailies, second and third backup. A step never runs if the one before it failed.

## Where Perplexity comes in

Perplexity Portable Computer is the harness, running the local model (PPLX 27B) on the GB10. The deterministic work (copying, hashing, rendering) is done by `offline-dit`; the agent does the parts that need judgment and planning:

1. **Plans the day** from the call sheet and script supervisor report (PDF): cameras, rolls, scenes, naming, destinations, who gets what.
2. **Runs the fixed ingest order** for every card, reads the JSON each step returns and handles failures (re-copy, stop, warn) instead of blindly continuing.
3. **Reads slates** from extracted stills and names clips.
4. **Compares** the call sheet with what was shot and explains the gaps.
5. **Answers the crew** ("is B007 on both shuttles?", "which circled takes of scene 12 are missing?").
6. **Reports** at wrap: writes the summary into the camera report and, with connectors, posts it to Slack and emails editorial.

All inference runs locally. Footage never leaves the machine.

## Requirements

- Dell Pro Precision with GB10 (target system, DGX OS / Ubuntu arm64) or any Linux/macOS machine with Python 3.10+ and ffmpeg.
- Perplexity Portable Computer with a local model (PPLX 27B or Qwen 3.8 27B on GB10).
- `tesseract-ocr` for reading slates locally (installed by `scripts/install.sh`; without it, clips are flagged for a manual slate check).

## Install

```bash
git clone https://github.com/balderasmx2/portable-dit ~/offline-dit
cd ~/offline-dit
bash scripts/install.sh
```

## Try it in two minutes (no real footage needed)

```bash
.venv/bin/offline-dit init ~/dit-demo                   # example project: config, show LUTs, scene CDLs, expected takes
scripts/make_test_cards.sh ~/dit-demo/cards              # fake cards with a slate on each clip: A008 (one clip with dropped frames), B005 (one clip at 25 fps)
export OFFLINE_DIT_CONFIG=~/dit-demo/project.yaml
# one command per card: validate, offload+verify, analyze, read slates (local OCR), dailies,
# backups, safe-to-format, compare with the call sheet, reports
.venv/bin/offline-dit day ~/dit-demo/cards/A008 A008 --expected ~/dit-demo/expected_day02.csv
.venv/bin/offline-dit day ~/dit-demo/cards/B005 B005
.venv/bin/offline-dit deliver                            # editorial package
```

Outputs land in `~/dit-demo/work/LUM/D02/` (dailies, reports, state) and `~/dit-demo/drives/` (the three verified copies). Because the demo puts every copy on one disk, `status` answers "not safe to format" on purpose; point the destinations at real drives to get a YES.

## Use it with Perplexity Computer

The Perplexity plugin lives in [`perplexity-plugin/`](perplexity-plugin) (`plugin.json` + `skills/offline-dit/SKILL.md`), kept in its own small folder so the importer does not pick up the example LUTs. The skill teaches Computer the DIT workflow and how to drive the `offline-dit` command line.

1. In Perplexity, open **Plugins > Add custom > Import plugin or skill from GitHub** and paste `https://github.com/balderasmx2/portable-dit/tree/main/perplexity-plugin`.
2. Authorize Computer to read and write the folders it needs: the card mount point, every destination drive, the project folder and the delivery folder. Writes outside authorized folders are refused by the sandbox, which is what you want on set.
3. Pick the local model (PPLX 27B) and check the chat says you are working locally.
4. Start a task, for example: *"Use the offline-dit skill. Run `~/offline-dit/.venv/bin/offline-dit -c ~/dit-demo/project.yaml day ~/dit-demo/cards/A008 A008 --expected ~/dit-demo/expected_day02.csv` and explain the result. Do not do any step yourself."*

The skill is deliberately short: the agent runs one command per card and explains its JSON. Every DIT step (copies, hashes, slates, reports) happens inside the tool, so a smaller local model cannot skip or improvise steps.

### Recommended on set: the local MCP server

Computer's sandbox only writes inside folders you pick for a task, but a DIT has to write to shuttle drives and a NAS. Perplexity runs **local (stdio) MCP servers outside the sandbox**, so register `offline-dit-mcp` once and the agent gets the DIT tools (scan, offload, analyze, dailies, backup, status, compare, reports...) with writes limited to the destinations in your project file:

1. In Perplexity: **Menu > Settings > MCP servers > Add server > Local (stdio)**.
2. Command: `/home/<you>/offline-dit/.venv/bin/offline-dit-mcp` (full path, no `~`).
3. Environment variable: `OFFLINE_DIT_CONFIG=/home/<you>/dit-demo/project.yaml`.
4. Use Computer in Local mode. Local MCP servers only work there.

Without the MCP server, the skill drives the CLI through the shell, and every folder it writes to must be selected for the task (**Folders > Choose folder**).

## Project config

One YAML file per production day. See [`examples/project.yaml`](examples/project.yaml): project code and day, naming convention, destinations (one primary), cameras (expected codec, fps, resolution, show LUT), CDL folder (`ESC##.cdl`) and delivery folder.

## Commands

`scan`, `offload`, `analyze`, `dailies`, `backup`, `status`, `expected`, `compare`, `slate`, `assign`, `clips`, `reports`, `deliver`, `log`, `project`, `init`, `all`. Every command prints JSON. `offline-dit --help` for details.

## Tests

```bash
.venv/bin/pytest -q
```

The tests generate cards with ffmpeg and run a whole day, including a dropped-frame clip and a corrupted copy that must be caught.

## Limitations

- RAW formats (ARRIRAW, R3D, BRAW) are copied and verified like any file, but metadata and dailies need ffmpeg-readable media. Vendor RAW SDKs may not exist for Linux arm64.
- Analysis runs on recorded clips as they arrive, not on the live camera feed.
- Image quality control (exposure, focus, noise) is intentionally out of scope.
- The example show LUTs are simple curves made for this demo, not vendor LUTs.

## Credits

- Slate reading and call sheet vs shot ideas inspired by [Letz-AI/letzai-hybrid-filmmaker-toolkit](https://github.com/Letz-AI/letzai-hybrid-filmmaker-toolkit) (MIT). No code was copied.
- The open-standards approach (ASC MHL, ASC CDL, OTIO) follows the direction of industry media pipelines such as Netflix's Media Production Suite. This project is not affiliated with Netflix.
- [ascmhl](https://github.com/ascmitc/mhl), [OpenTimelineIO](https://github.com/AcademySoftwareFoundation/OpenTimelineIO), [xxHash](https://github.com/Cyan4973/xxHash), [FFmpeg](https://ffmpeg.org).

## License

Apache 2.0. See [LICENSE](LICENSE).

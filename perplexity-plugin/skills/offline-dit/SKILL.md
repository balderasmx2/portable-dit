---
name: offline-dit
description: Act as the DIT on a film set, fully offline. Use when the user mentions camera cards, offloads, backups, checksums, MHL, dailies, LUTs, CDLs, camera reports, call sheets vs what was shot, slates, or handing footage to editorial. Do not use for color grading creative decisions, image quality judgment, or generating video.
---

# Offline DIT

ONE command does the whole card. You do not do any DIT step yourself.

## For each camera card, run exactly this (one command, nothing before it)

```
~/offline-dit/.venv/bin/offline-dit -c <PROJECT>/project.yaml day <CARD_FOLDER> <ROLL> --expected <PROJECT>/expected_day02.csv
```

- `<CARD_FOLDER>` is the card, e.g. `~/dit-demo/cards/A008`. `<ROLL>` is its name, e.g. `A008`.
- Leave out `--expected ...` if there is no call sheet CSV.
- If the MCP tool `run_card` exists, call it with the same values instead.

## Forbidden

- Do not copy, rename, move, hash, transcode or delete any file yourself (no cp, mv, rsync, xxhsum, ffmpeg, python).
- Do not write your own report, manifest, hashes file or folders. The tool writes all of them.
- Do not edit project.yaml. Never touch the camera originals.
- If the command fails or is not found, STOP. Show the exact command and error. Do not work around it.

## Then explain the JSON it printed, in this order

1. `safe_to_format`: YES or NO, and quote `reason` word for word.
2. Every clip with `alerts` (dropped frames, wrong fps or codec, missing timecode).
3. `slates`: the scene and take read for each clip; list clips with `needs_review`.
4. `call_sheet`: missing takes and missing rolls.
5. `outputs`: list the paths exactly as printed (PDF report, ALE, EDL, OTIO, dailies, copies).

If `ok` is false, name the step that failed and its `error`. Say only what the JSON says.

## Other commands (only if the user asks)

`status <ROLL>`, `clips <ROLL>`, `assign <clip> <scene> <take>` (fix a slate the tool could not read, then
`reports`), `deliver` (editorial package), `log`. Same prefix: `~/offline-dit/.venv/bin/offline-dit -c <PROJECT>/project.yaml`.

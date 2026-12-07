#!/usr/bin/env bash
# Install offline-dit on the GB10 (Ubuntu / DGX OS, arm64) or any Linux/macOS box.
# Usage: bash scripts/install.sh
set -euo pipefail
cd "$(dirname "$0")/.."
need=()
for t in ffmpeg ffprobe python3 tesseract; do command -v "$t" >/dev/null || need+=("$t"); done
if ((${#need[@]})); then
  echo "Installing system packages: ffmpeg python3-venv tesseract-ocr (slate reading)"
  sudo apt-get update && sudo apt-get install -y ffmpeg python3-venv tesseract-ocr
fi
python3 -m venv .venv
.venv/bin/pip install --upgrade pip >/dev/null
.venv/bin/pip install -e ".[test]"
echo
echo "Installed. Try:"
echo "  .venv/bin/offline-dit init ~/dit-demo"
echo "  scripts/make_test_cards.sh ~/dit-demo/cards"
echo "  .venv/bin/offline-dit -c ~/dit-demo/project.yaml day ~/dit-demo/cards/A008 A008 --expected ~/dit-demo/expected_day02.csv"

#!/usr/bin/env bash
# Generate fake camera cards for testing (no real footage needed).
# Usage: scripts/make_test_cards.sh [output_dir] [seconds] [width]x[height]
# Cards: A008 (3 clips, one with dropped frames) and B005 (2 clips, one at the wrong frame rate).
set -euo pipefail
OUT="${1:-demo/cards}"; SECS="${2:-6}"; SIZE="${3:-1920x1080}"
mkdir -p "$OUT"
FONT="$(fc-match -f '%{file}' 'DejaVu Sans:bold' 2>/dev/null || true)"
clip () { # card name tc rate extra_vf seconds_offset scene take
  local card=$1 name=$2 tc=$3 rate=$4 vf=${5:-null} extra=${6:-0} scene=${7:-} take=${8:-}
  if [[ -n "$scene" ]]; then  # a simple slate card over the first second, for slate reading
    local ff=""; [[ -n "$FONT" ]] && ff="fontfile=$FONT:"
    local en="enable='lt(t,1.2)'" st="${ff}fontcolor=white:fontsize=h/10:x=(w-tw)/2"
    local slate="drawbox=x=0:y=0:w=iw:h=ih:color=black:t=fill:$en"
    slate+=",drawtext=${st}:text='LA ULTIMA MAREA':y=h*0.22:$en"
    slate+=",drawtext=${st}:text='ROLL $card':y=h*0.42:$en"
    slate+=",drawtext=${st}:text='SCENE $scene   TAKE $take':y=h*0.62:$en"
    if [[ "$vf" == "null" ]]; then vf="$slate"; else vf="$slate,$vf"; fi
  fi
  mkdir -p "$OUT/$card/Clips"
  ffmpeg -v error -y -f lavfi -i "testsrc2=size=$SIZE:rate=$rate" -f lavfi -i "sine=frequency=1000:sample_rate=48000" \
    -t "$(awk -v a="$SECS" -v b="$extra" 'BEGIN{print a+b}')" -vf "$vf" -fps_mode passthrough -timecode "$tc" \
    -c:v prores_ks -profile:v 1 -c:a pcm_s24le -metadata reel_name="$card" "$OUT/$card/Clips/$name.mov"
}
clip A008 A008C001_261207_R1AB 10:12:00:00 24000/1001 null 0 13 1
clip A008 A008C002_261207_R1AB 10:15:30:00 24000/1001 "select='not(between(n\,40\,42))'" 1.5 13 2
clip A008 A008C003_261207_R1AB 10:19:10:00 24000/1001 null 3 13 3
clip B005 B005C001_261207_FX6 10:12:02:00 24000/1001 null 0.5 13 1
clip B005 B005C002_261207_FX6 10:15:31:00 25 null 2 13 2
echo "Cards in $OUT: $(ls "$OUT")"

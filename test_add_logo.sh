#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

INPUT_DIR="$TMP_DIR/input"
OUTPUT_DIR="$TMP_DIR/output"
LOGO_FILE="$TMP_DIR/logo.png"
END_SLIDE_FILE="$TMP_DIR/end-slide.jpg"
MUSIC_DIR="$TMP_DIR/music"
mkdir -p "$INPUT_DIR"
mkdir -p "$MUSIC_DIR"

ffmpeg -y -v error \
  -f lavfi -i testsrc2=size=64x96:rate=15:duration=1 \
  -f lavfi -i sine=frequency=1000:duration=1 \
  -shortest -c:v libx264 -pix_fmt yuv420p -c:a aac \
  "$INPUT_DIR/My Sample.mp4"

ffmpeg -y -v error \
  -f lavfi -i smptebars=size=64x96:rate=15:duration=1 \
  -f lavfi -i sine=frequency=800:duration=1 \
  -shortest -c:v libx264 -pix_fmt yuv420p -c:a aac \
  "$INPUT_DIR/Second Sample.mp4"

ffmpeg -y -v error \
  -f lavfi -i color=c=red@0.8:s=40x12:d=1 \
  -frames:v 1 "$LOGO_FILE"

ffmpeg -y -v error \
  -f lavfi -i color=c=white:s=64x96:d=1 \
  -frames:v 1 "$END_SLIDE_FILE"

ffmpeg -y -v error \
  -f lavfi -i sine=frequency=440:duration=5 \
  -c:a libmp3lame "$MUSIC_DIR/test-track.mp3"

"$ROOT_DIR/add_logo.sh" \
  --input "$INPUT_DIR" \
  --output "$OUTPUT_DIR" \
  --logo "$LOGO_FILE" \
  --end-slide "$END_SLIDE_FILE" \
  --music-dir "$MUSIC_DIR" \
  --logo-width-percent 40 \
  --margin-percent 4 \
  --suffix "_out" \
  --end-slide-seconds 3 \
  --no-auto-fit-size \
  --crf 28 \
  --preset ultrafast >/dev/null

OUT_FILE="$OUTPUT_DIR/My Sample_out.mp4"
SECOND_OUT_FILE="$OUTPUT_DIR/Second Sample_out.mp4"

if [[ ! -f "$OUT_FILE" ]]; then
  echo "Expected output file was not created: $OUT_FILE" >&2
  exit 1
fi

if [[ ! -f "$SECOND_OUT_FILE" ]]; then
  echo "Expected second output file was not created: $SECOND_OUT_FILE" >&2
  exit 1
fi

if [[ -f "$OUTPUT_DIR/My Sample.mp4" ]]; then
  echo "Output should preserve the base name with the configured suffix." >&2
  exit 1
fi

dimensions="$(ffprobe -v error -select_streams v:0 -show_entries stream=width,height -of csv=p=0:s=x "$OUT_FILE")"
if [[ "$dimensions" != "64x96" ]]; then
  echo "Expected output dimensions 64x96, got $dimensions" >&2
  exit 1
fi

audio_streams="$(ffprobe -v error -select_streams a -show_entries stream=index -of csv=p=0 "$OUT_FILE" | wc -l | tr -d ' ')"
if [[ "$audio_streams" -lt 1 ]]; then
  echo "Expected output to include the replacement music audio stream." >&2
  exit 1
fi

duration="$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$OUT_FILE")"
awk -v duration="$duration" 'BEGIN { exit !(duration >= 3.8 && duration <= 4.3) }' || {
  echo "Expected output duration to be about 4 seconds, got $duration" >&2
  exit 1
}

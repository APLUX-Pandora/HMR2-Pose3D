#!/bin/bash
# Compare NV12 EGL (Pandora::VisionEgl), NV12 CPU NEON, and RGB input paths into pandorahmrpreproc.
# Note: always feed hardware-decoded NV12 directly into pandorahmrpreproc; avoid videoconvert to RGB.
# Usage:
#   source gstreamer/setup_env.sh
#   FORMAT=all gstreamer/examples/05_input_formats.sh [VIDEO=samples/videos/solo_dance.mp4]
# Environment overrides: FORMAT=egl|cpu|rgb|all MODEL=models PRECISION=w8a16 DEVICE_ID=0
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
DEMO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
. "$SCRIPT_DIR/../basics/profile.sh"

VIDEO="${1:-$DEMO_ROOT/samples/videos/solo_dance.mp4}"
MODEL="${MODEL:-$DEMO_ROOT/models}"
PRECISION="${PRECISION:-w8a16}"
DEVICE_ID="${DEVICE_ID:-0}"
FORMAT="${FORMAT:-all}"

[ -f "$VIDEO" ] || { echo "Video not found: $VIDEO" >&2; exit 1; }
[ -d "$MODEL" ] || { echo "Model directory not found: $MODEL (download the model first)" >&2; exit 1; }

VIDEO_ABS="$(realpath "$VIDEO")"
MODEL_ABS="$(realpath "$MODEL")"

run_mode() {
  local mode="$1"
  local backend="$2"
  local fmt="$3"
  echo "=== Testing mode=$mode (backend=$backend, format=$fmt) ==="
  local t0 t1
  t0="$(date +%s%3N)"
  if [ "$fmt" = "NV12" ]; then
    gst-launch-1.0 -q \
      filesrc location="$VIDEO_ABS" ! qtdemux ! h264parse ! $H264_DEC ! \
      "$HW_CAPS" ! $QUEUE ! \
      pandorahmrpreproc backend="$backend" max-persons=4 ! \
      $QUEUE ! pandorahmrinfer model="$MODEL_ABS" precision="$PRECISION" device-id="$DEVICE_ID" ! \
      $QUEUE ! pandorahmrpost max-detections=4 ! \
      fakesink sync=false
  else
    gst-launch-1.0 -q \
      filesrc location="$VIDEO_ABS" ! qtdemux ! h264parse ! $H264_DEC ! \
      videoconvert ! "video/x-raw,format=$fmt" ! $QUEUE ! \
      pandorahmrpreproc backend="$backend" max-persons=4 ! \
      $QUEUE ! pandorahmrinfer model="$MODEL_ABS" precision="$PRECISION" device-id="$DEVICE_ID" ! \
      $QUEUE ! pandorahmrpost max-detections=4 ! \
      fakesink sync=false
  fi
  t1="$(date +%s%3N)"
  echo "mode=$mode completed in $((t1 - t0)) ms"
}

case "$FORMAT" in
  egl|EGL) run_mode egl egl NV12 ;;
  cpu|CPU) run_mode cpu cpu NV12 ;;
  rgb|RGB) run_mode rgb cpu RGB ;;
  all|ALL)
    run_mode egl egl NV12
    run_mode cpu cpu NV12
    run_mode rgb cpu RGB
    ;;
  *)
    echo "Unknown FORMAT=$FORMAT (use egl|cpu|rgb|all)" >&2
    exit 1
    ;;
esac

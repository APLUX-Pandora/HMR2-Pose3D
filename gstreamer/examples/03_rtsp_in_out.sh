#!/bin/bash
# Pull a live RTSP stream, run the v2 three-element HMR2 chain with a leaky queue
# so inference never backs up the live decoder.
# Usage:
#   # Terminal 1: gstreamer/basics/05_rtsp_serve.sh samples/videos/solo_dance.mp4
#   # Terminal 2:
#   source gstreamer/setup_env.sh
#   gstreamer/examples/03_rtsp_in_out.sh [RTSP_URL=rtsp://127.0.0.1:8554/live]
# Environment overrides: MODEL=models PRECISION=w8a16 MAX_PERSONS=4 INTERVAL=0 DEVICE_ID=0
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
DEMO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
. "$SCRIPT_DIR/../basics/profile.sh"

RTSP_URL="${1:-rtsp://127.0.0.1:8554/live}"
MODEL="${MODEL:-$DEMO_ROOT/models}"
PRECISION="${PRECISION:-w8a16}"
MAX_PERSONS="${MAX_PERSONS:-4}"
INTERVAL="${INTERVAL:-0}"
DEVICE_ID="${DEVICE_ID:-0}"

[ -d "$MODEL" ] || { echo "Model directory not found: $MODEL (download the model first)" >&2; exit 1; }
MODEL_ABS="$(realpath "$MODEL")"

echo "Pulling $RTSP_URL -> pandorahmrpreproc -> pandorahmrinfer -> pandorahmrpost (Ctrl-C to stop)"
exec gst-launch-1.0 -e \
  rtspsrc location="$RTSP_URL" protocols=tcp latency=100 ! \
  rtph264depay ! h264parse ! $H264_DEC ! "$HW_CAPS" ! \
  queue max-size-buffers=1 leaky=downstream ! \
  pandorahmrpreproc max-persons="$MAX_PERSONS" interval="$INTERVAL" ! \
  queue ! pandorahmrinfer model="$MODEL_ABS" precision="$PRECISION" device-id="$DEVICE_ID" ! \
  queue ! pandorahmrpost max-detections="$MAX_PERSONS" ! \
  fakesink sync=false

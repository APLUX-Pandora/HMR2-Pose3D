#!/bin/bash
# Multi-person 3D human pose pipeline cascading upstream Pandora YOLOv8s-Pose (w8a8)
# ahead of HMR2-Pose3D (w8a16) on the same NPU Runtime, drawing skeletons via pandoraoverlay,
# and serving the result as an RTSP stream.
#
# Prerequisites (from https://github.com/APLUX-Pandora/YOLOv8-Pose):
#   1. Download yolov8s_pose (w8a8) into upstream_models/yolov8s_pose
#   2. Add the YOLOv8-Pose gstreamer/plugins directory to GST_PLUGIN_PATH (or set POSE_PLUGIN_DIR)
#
# Usage:
#   source gstreamer/setup_env.sh
#   POSE_PLUGIN_DIR=/path/to/YOLOv8-Pose/gstreamer/plugins \
#     gstreamer/examples/06_yolov8_pose_combo.sh [VIDEO=samples/videos/duo_workout.mp4]
# Environment overrides: MODEL=models POSE_MODEL=upstream_models/yolov8s_pose PRECISION=w8a16 SCORE=0.5 MAX_PERSONS=4 INTERVAL=0 DEVICE_ID=0 PORT=8554
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
DEMO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
. "$SCRIPT_DIR/../basics/profile.sh"

VIDEO="${1:-$DEMO_ROOT/samples/videos/duo_workout.mp4}"
MODEL="${MODEL:-$DEMO_ROOT/models}"
POSE_MODEL="${POSE_MODEL:-$DEMO_ROOT/upstream_models/yolov8s_pose}"
POSE_PLUGIN_DIR="${POSE_PLUGIN_DIR:-}"
PRECISION="${PRECISION:-w8a16}"
SCORE="${SCORE:-0.5}"
MAX_PERSONS="${MAX_PERSONS:-4}"
INTERVAL="${INTERVAL:-0}"
DEVICE_ID="${DEVICE_ID:-0}"
PORT="${PORT:-8554}"

if [ -n "$POSE_PLUGIN_DIR" ]; then
  export GST_PLUGIN_PATH="$POSE_PLUGIN_DIR${GST_PLUGIN_PATH:+:$GST_PLUGIN_PATH}"
fi

[ -f "$VIDEO" ] || { echo "Video not found: $VIDEO" >&2; exit 1; }
[ -d "$MODEL" ] || { echo "HMR2 model directory not found: $MODEL (download the model first)" >&2; exit 1; }
[ -f "$POSE_MODEL/model.json" ] || {
  echo "YOLOv8s-Pose model not found: $POSE_MODEL/model.json (download yolov8s_pose w8a8 from APLUX-Pandora/YOLOv8-Pose)" >&2
  exit 1
}
for elem in pandorayolov8posepreproc pandorayolov8poseinfer pandorayolov8posepost; do
  if ! gst-inspect-1.0 "$elem" >/dev/null 2>&1; then
    echo "Missing GStreamer element '$elem'. Add APLUX-Pandora/YOLOv8-Pose gstreamer/plugins to GST_PLUGIN_PATH or set POSE_PLUGIN_DIR." >&2
    exit 1
  fi
done

VIDEO_ABS="$(realpath "$VIDEO")"
MODEL_ABS="$(realpath "$MODEL")"
POSE_MODEL_ABS="$(realpath "$POSE_MODEL")"
ENC_OPTS="$(h264_enc_opts 4000000)"

LAUNCH="( filesrc location=\"$VIDEO_ABS\" ! qtdemux ! h264parse ! $H264_DEC ! $HW_CAPS ! $QUEUE ! pandorayolov8posepreproc interval=$INTERVAL ! $QUEUE ! pandorayolov8poseinfer model=\"$POSE_MODEL_ABS\" precision=w8a8 device-id=$DEVICE_ID ! $QUEUE ! pandorayolov8posepost score-threshold=$SCORE max-detections=$MAX_PERSONS ! $QUEUE ! pandorahmrpreproc max-persons=$MAX_PERSONS person-class-id=0 interval=$INTERVAL ! $QUEUE ! pandorahmrinfer model=\"$MODEL_ABS\" precision=$PRECISION device-id=$DEVICE_ID ! $QUEUE ! pandorahmrpost max-detections=$MAX_PERSONS ! pandoraoverlay ! $QUEUE ! $H264_ENC $ENC_OPTS ! h264parse ! rtph264pay name=pay0 pt=96 config-interval=1 )"

IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
echo "Serving rtsp://${IP:-<board-ip>}:$PORT/pose3d (Ctrl-C to stop)"

if command -v gst-rtsp-server >/dev/null 2>&1; then
  exec gst-rtsp-server -a 0.0.0.0 -p "$PORT" -m /pose3d "$LAUNCH"
fi

exec /usr/bin/python3 - "$PORT" "$LAUNCH" << 'PY'
import signal, sys, gi
gi.require_version("Gst", "1.0")
gi.require_version("GstRtspServer", "1.0")
from gi.repository import GLib, Gst, GstRtspServer
Gst.init(None)
port, launch = sys.argv[1], sys.argv[2]
server = GstRtspServer.RTSPServer()
server.set_address("0.0.0.0")
server.set_service(port)
factory = GstRtspServer.RTSPMediaFactory()
factory.set_launch(launch)
factory.set_shared(True)
server.get_mount_points().add_factory("/pose3d", factory)
server.attach(None)
loop = GLib.MainLoop()
signal.signal(signal.SIGINT, lambda *_: loop.quit())
signal.signal(signal.SIGTERM, lambda *_: loop.quit())
loop.run()
PY

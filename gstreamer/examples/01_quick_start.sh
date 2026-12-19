#!/bin/bash
# Decode a video file with the board's hardware decoder, run 3D human pose estimation
# with the v2 three-element chain (pandorahmrpreproc -> pandorahmrinfer -> pandorahmrpost),
# draw boxes and 24-joint skeletons via pandoraoverlay, re-encode with the hardware encoder,
# and serve as an RTSP stream.
# Usage:
#   source gstreamer/setup_env.sh
#   gstreamer/examples/01_quick_start.sh [VIDEO=samples/videos/solo_dance.mp4]
# Environment overrides: MODEL=models PRECISION=w8a16 MAX_PERSONS=4 INTERVAL=0 DEVICE_ID=0 PORT=8554
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
DEMO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
. "$SCRIPT_DIR/../basics/profile.sh"

VIDEO="${1:-$DEMO_ROOT/samples/videos/solo_dance.mp4}"
MODEL="${MODEL:-$DEMO_ROOT/models}"
PRECISION="${PRECISION:-w8a16}"
MAX_PERSONS="${MAX_PERSONS:-4}"
INTERVAL="${INTERVAL:-0}"
DEVICE_ID="${DEVICE_ID:-0}"
PORT="${PORT:-8554}"

[ -f "$VIDEO" ] || { echo "Video not found: $VIDEO" >&2; exit 1; }
[ -d "$MODEL" ] || { echo "Model directory not found: $MODEL (download the model first)" >&2; exit 1; }

VIDEO_ABS="$(realpath "$VIDEO")"
MODEL_ABS="$(realpath "$MODEL")"
ENC_OPTS="$(h264_enc_opts 4000000)"

LAUNCH="( filesrc location=\"$VIDEO_ABS\" ! qtdemux ! h264parse ! $H264_DEC ! $HW_CAPS ! $QUEUE ! pandorahmrpreproc max-persons=$MAX_PERSONS interval=$INTERVAL ! $QUEUE ! pandorahmrinfer model=\"$MODEL_ABS\" precision=$PRECISION device-id=$DEVICE_ID ! $QUEUE ! pandorahmrpost max-detections=$MAX_PERSONS ! pandoraoverlay ! $QUEUE ! $H264_ENC $ENC_OPTS ! h264parse ! rtph264pay name=pay0 pt=96 config-interval=1 )"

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

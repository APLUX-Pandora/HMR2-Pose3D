#!/bin/bash
# Decode N video streams in parallel through a shared v2 three-element chain
# (pandorahmrpreproc.sink_%u -> pandorahmrinfer -> pandorahmrpost.src_%u -> pandoraoverlay),
# compose them into a grid, and serve the combined RTSP stream.
# Usage:
#   source gstreamer/setup_env.sh
#   N=2 INTERVAL=1 gstreamer/examples/02_many_streams.sh [VIDEO=samples/videos/solo_dance.mp4]
# Environment overrides: N=2 INTERVAL=0 MODEL=models PRECISION=w8a16 MAX_PERSONS=2 DEVICE_ID=0 PORT=8554
set -euo pipefail

ulimit -n 65536 2>/dev/null || true

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
DEMO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
. "$SCRIPT_DIR/../basics/profile.sh"

VIDEO="${1:-$DEMO_ROOT/samples/videos/solo_dance.mp4}"
MODEL="${MODEL:-$DEMO_ROOT/models}"
PRECISION="${PRECISION:-w8a16}"
MAX_PERSONS="${MAX_PERSONS:-2}"
INTERVAL="${INTERVAL:-0}"
DEVICE_ID="${DEVICE_ID:-0}"
N="${N:-2}"
PORT="${PORT:-8554}"

[ -f "$VIDEO" ] || { echo "Video not found: $VIDEO" >&2; exit 1; }
[ -d "$MODEL" ] || { echo "Model directory not found: $MODEL (download the model first)" >&2; exit 1; }

VIDEO_ABS="$(realpath "$VIDEO")"
MODEL_ABS="$(realpath "$MODEL")"
ENC_OPTS="$(h264_enc_opts 6000000)"

COLS=2
TILE_W=640
TILE_H=360
COMP_QUEUE="queue max-size-buffers=8 max-size-bytes=0 max-size-time=0"
PAD_OPTS=""
DEC_BRANCHES=""
POST_BRANCHES=""
for i in $(seq 0 $((N - 1))); do
  X=$(( (i % COLS) * TILE_W ))
  Y=$(( (i / COLS) * TILE_H ))
  PAD_OPTS="$PAD_OPTS $(composer_pad_opts "$i" "$X" "$Y" "$TILE_W" "$TILE_H")"
  DEC_BRANCHES="$DEC_BRANCHES filesrc location=\"$VIDEO_ABS\" ! qtdemux ! h264parse ! $H264_DEC ! $HW_CAPS ! $QUEUE ! pre.sink_$i"
  POST_BRANCHES="$POST_BRANCHES post.src_$i ! pandoraoverlay ! $COMP_QUEUE ! comp.sink_$i"
done

CHAIN="pandorahmrpreproc name=pre max-persons=$MAX_PERSONS interval=$INTERVAL ! $QUEUE ! pandorahmrinfer model=\"$MODEL_ABS\" precision=$PRECISION device-id=$DEVICE_ID ! $QUEUE ! pandorahmrpost name=post max-detections=$MAX_PERSONS"

COMP_CAPS="${HW_CAPS},width=$((COLS * TILE_W)),height=$(( ((N + COLS - 1) / COLS) * TILE_H ))"
if [ "${BOARD_STACK:-qti}" = "v4l2" ]; then
  COMP_CAPS="${COMP_CAPS},framerate=30/1,colorimetry=bt601"
fi

LAUNCH="( $DEC_BRANCHES $CHAIN $POST_BRANCHES $COMPOSER name=comp background=$COMPOSER_BG $COMPOSER_OPTS $PAD_OPTS ! $COMP_CAPS ! $QUEUE ! $H264_ENC $ENC_OPTS ! h264parse ! rtph264pay name=pay0 pt=96 config-interval=1 )"

IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
echo "Serving $N streams at rtsp://${IP:-<board-ip>}:$PORT/mosaic (Ctrl-C to stop)"

if command -v gst-rtsp-server >/dev/null 2>&1; then
  exec gst-rtsp-server -a 0.0.0.0 -p "$PORT" -m /mosaic "$LAUNCH"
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
server.get_mount_points().add_factory("/mosaic", factory)
server.attach(None)
loop = GLib.MainLoop()
signal.signal(signal.SIGINT, lambda *_: loop.quit())
signal.signal(signal.SIGTERM, lambda *_: loop.quit())
loop.run()
PY

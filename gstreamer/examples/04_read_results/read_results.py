#!/usr/bin/env python3
"""Read pandora-detections messages and frames produced by the v2 three-element HMR2 chain in Python."""
import argparse
import os
import subprocess
import sys
from pathlib import Path
from typing import Tuple

import gi

gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst  # noqa: E402


def resolve_board_profile() -> Tuple[str, str]:
    dec = os.environ.get("H264_DEC", "").strip()
    caps = os.environ.get("HW_CAPS", "").strip()
    if dec and caps:
        return dec, caps
    profile = Path(__file__).resolve().parents[2] / "basics" / "profile.sh"
    out = subprocess.check_output(
        ["bash", "-lc", f'. "{profile}" && printf "%s\\n%s" "$H264_DEC" "$HW_CAPS"'],
        text=True,
    )
    lines = [line.strip() for line in out.splitlines()]
    if len(lines) < 2 or not lines[0] or not lines[1]:
        raise RuntimeError("Could not resolve H264_DEC and HW_CAPS from gstreamer/basics/profile.sh")
    return dec or lines[0], caps or lines[1]


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect v2 HMR2 GStreamer pipeline results.")
    parser.add_argument("--video", default="samples/videos/solo_dance.mp4")
    parser.add_argument("--model", default="models")
    parser.add_argument("--precision", default="w8a16")
    parser.add_argument("--device-id", type=int, default=0)
    parser.add_argument("--max-frames", type=int, default=10)
    args = parser.parse_args()

    Gst.init(None)
    video = str(Path(args.video).resolve())
    model = str(Path(args.model).resolve())
    dec, hw_caps = resolve_board_profile()

    pipe_str = (
        f'filesrc location="{video}" ! qtdemux ! h264parse ! {dec} ! '
        f'{hw_caps} ! queue ! '
        f'pandorahmrpreproc name=pre max-persons=4 ! queue ! '
        f'pandorahmrinfer name=inf model="{model}" precision={args.precision} device-id={args.device_id} ! queue ! '
        f'pandorahmrpost name=post max-detections=4 post-messages=true ! '
        f'fakesink name=sink sync=false'
    )
    pipeline = Gst.parse_launch(pipe_str)
    post = pipeline.get_by_name("post")
    src_pad = post.get_static_pad("src_0")
    state = {"frames": 0, "messages": 0, "had_error": False}
    loop = GLib.MainLoop()

    def on_buffer(_pad, info):
        buf = info.get_buffer()
        if buf is None:
            return Gst.PadProbeReturn.OK
        state["frames"] += 1
        pts_ms = buf.pts / 1e6 if buf.pts != Gst.CLOCK_TIME_NONE else -1.0
        print(f"frame={state['frames']:03d} pts_ms={pts_ms:.1f} size={buf.get_size()}")
        if state["frames"] >= args.max_frames:
            GLib.idle_add(loop.quit)
        return Gst.PadProbeReturn.OK

    if src_pad is not None:
        src_pad.add_probe(Gst.PadProbeType.BUFFER, on_buffer)

    bus = pipeline.get_bus()
    bus.add_signal_watch()

    def on_message(_bus, msg):
        if msg.type == Gst.MessageType.ELEMENT:
            st = msg.get_structure()
            if st is not None and st.get_name() == "pandora-detections":
                state["messages"] += 1
                ok_s, stream_id = st.get_uint("stream")
                ok_p, pts = st.get_uint64("pts")
                ok_c, count = st.get_uint("count")
                pts_ms = (pts / 1e6) if (ok_p and pts != Gst.CLOCK_TIME_NONE) else -1.0
                print(
                    f"pandora-detections stream={stream_id if ok_s else 0} "
                    f"pts_ms={pts_ms:.1f} count={count if ok_c else 0}"
                )
        elif msg.type == Gst.MessageType.EOS:
            loop.quit()
        elif msg.type == Gst.MessageType.ERROR:
            err, dbg = msg.parse_error()
            print(f"ERROR: {err} ({dbg})", file=sys.stderr)
            state["had_error"] = True
            loop.quit()

    bus.connect("message", on_message)
    sret = pipeline.set_state(Gst.State.PLAYING)
    if sret == Gst.StateChangeReturn.FAILURE:
        print("ERROR: Failed to transition pipeline to PLAYING", file=sys.stderr)
        pipeline.set_state(Gst.State.NULL)
        return 1
    try:
        loop.run()
    finally:
        pipeline.set_state(Gst.State.NULL)
    print(f"Processed {state['frames']} frame(s), {state['messages']} pandora-detections message(s)")
    return 1 if state["had_error"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

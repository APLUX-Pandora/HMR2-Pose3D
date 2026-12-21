#!/usr/bin/python3
"""Video worker of the HMR2-Pose3D GStreamer Web Demo.

Runs up to 4 hardware-decoded video streams through the split three-element
HMR2-Pose3D chain (``pandorahmrpreproc -> pandorahmrinfer -> pandorahmrpost``),
optionally preceded by ``pandorayolov5preproc -> pandorayolov5infer -> pandorayolov5post``
for multi-person detection and empty-frame suppression, draws skeletons with
``pandoraoverlay``, and serves two RTSP outputs:
  rtsp://<device>:<rtsp-port>/overview  all streams in a grid, 1920x1080
  rtsp://<device>:<rtsp-port>/zoom      selected stream at its own resolution
"""

import argparse
from collections import OrderedDict
import json
import os
import resource
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstApp", "1.0")
gi.require_version("GstRtspServer", "1.0")
gi.require_version("GstVideo", "1.0")
from gi.repository import GLib, Gst, GstApp, GstRtspServer, GstVideo  # noqa: E402, F401

ROOT = Path(__file__).resolve().parents[2]
MAX_STREAMS = 4
INTERVAL_MIN = 0
INTERVAL_MAX = 1000
DEFAULT_INTERVAL = 1
MAX_PERSONS_MIN = 1
MAX_PERSONS_MAX = 16
DEFAULT_MAX_PERSONS = 4
LIVE_QUEUE = "queue max-size-buffers=1 leaky=downstream"
OVERVIEW = (1920, 1080)
QUEUE = "queue max-size-buffers=2 max-size-bytes=0 max-size-time=0"
QUEUE_LEAKY = "queue max-size-buffers=2 max-size-bytes=0 max-size-time=0 leaky=downstream"
ENCODE_QTI = "control-rate=constant idr-interval=30 target-bitrate={bitrate}"
ENCODE_V4L2 = "extra-controls=controls,video_bitrate={bitrate}"
OUTPUTS = {"overview": 8_000_000, "zoom": 6_000_000}


def board_profile():
    """Read hardware element names and caps from gstreamer/basics/profile.sh."""
    keys = ["BOARD_STACK", "H264_DEC", "H264_ENC", "HW_CAPS", "COMPOSER", "COMPOSER_OPTS", "COMPOSER_BG"]
    script = '. "$1"; ' + "; ".join(f'printf "%s\\n" "${k}"' for k in keys)
    out = subprocess.run(
        ["bash", "-c", script, "_", str(ROOT / "gstreamer/basics/profile.sh")],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split("\n")
    return dict(zip(keys, out))


def probe(source, target):
    """Verify SOURCE is H.264 up to 1920x1088 and extract byte-stream H.264 to TARGET."""
    Gst.init(None)
    pipe = Gst.parse_launch(
        f'filesrc location="{source}" ! qtdemux ! h264parse name=hp config-interval=-1 '
        f'! video/x-h264,stream-format=byte-stream,alignment=au ! filesink location="{target}"'
    )
    hp = pipe.get_by_name("hp")
    meta = {}

    def _on_caps(pad, _pspec):
        caps = pad.get_current_caps()
        if caps and caps.get_size() > 0:
            st = caps.get_structure(0)
            ok_w, w = st.get_int("width")
            ok_h, h = st.get_int("height")
            if ok_w and ok_h:
                meta["width"], meta["height"] = w, h
            ok_f, num, den = st.get_fraction("framerate")
            if ok_f and num and den:
                meta["num"], meta["den"] = num, den

    hp.get_static_pad("src").connect("notify::caps", _on_caps)
    pipe.set_state(Gst.State.PLAYING)
    msg = pipe.get_bus().timed_pop_filtered(120 * Gst.SECOND, Gst.MessageType.EOS | Gst.MessageType.ERROR)
    ok_d, dur = pipe.query_duration(Gst.Format.TIME)
    if "width" not in meta:
        _on_caps(hp.get_static_pad("src"), None)
    pipe.set_state(Gst.State.NULL)
    if msg is None or msg.type != Gst.MessageType.EOS or "width" not in meta:
        Path(target).unlink(missing_ok=True)
        return {"error": "Could not read the H.264 stream (use an H.264 mp4 file)"}
    w, h = meta["width"], meta["height"]
    if w > 1920 or h > 1088:
        Path(target).unlink(missing_ok=True)
        return {"error": "Use video up to 1920x1080"}
    num, den = meta.get("num", 30), meta.get("den", 1)
    seconds = round(dur / Gst.SECOND, 1) if (ok_d and dur > 0) else 0.0
    return {
        "width": w,
        "height": h,
        "framerate": f"{num}/{den}",
        "seconds": seconds,
    }


class Output:
    """RTSP mount fed from an appsink; all clients share one media."""

    def __init__(self, server, mount):
        self.sources = []
        self.sink = None
        self.last_keyframe = None
        self.frames = 0
        self.bytes = 0
        self.lock = threading.Lock()
        factory = GstRtspServer.RTSPMediaFactory()
        factory.set_launch(
            "( appsrc name=src is-live=true format=time do-timestamp=true "
            "caps=video/x-h264,stream-format=byte-stream,alignment=au "
            "! h264parse ! rtph264pay name=pay0 pt=96 config-interval=-1 )"
        )
        factory.set_shared(True)
        factory.connect("media-configure", self.on_media)
        server.get_mount_points().add_factory(f"/{mount}", factory)

    def on_media(self, factory, media):
        src = media.get_element().get_by_name("src")
        with self.lock:
            self.sources.append(src)
            kf = self.last_keyframe
        media.connect("unprepared", lambda m: self._drop(src))
        if kf is not None:
            copy = kf.copy()
            copy.pts = copy.dts = Gst.CLOCK_TIME_NONE
            src.emit("push-buffer", copy)
        if self.sink is not None:
            ev = GstVideo.video_event_new_upstream_force_key_unit(Gst.CLOCK_TIME_NONE, True, 0)
            self.sink.send_event(ev)

    def _drop(self, src):
        with self.lock:
            if src in self.sources:
                self.sources.remove(src)

    def on_sample(self, sink):
        buf = sink.emit("pull-sample").get_buffer()
        self.frames += 1
        self.bytes += buf.get_size()
        is_key = not bool(buf.get_flags() & Gst.BufferFlags.DELTA_UNIT)
        with self.lock:
            if is_key or self.last_keyframe is None:
                self.last_keyframe = buf.copy()
            sources = list(self.sources)
        for src in sources:
            copy = buf.copy()
            copy.pts = copy.dts = Gst.CLOCK_TIME_NONE
            src.emit("push-buffer", copy)
        return Gst.FlowReturn.OK


class Worker:
    def __init__(self, config):
        self.config = config
        self.inputs = config["inputs"][:MAX_STREAMS]
        self.n = len(self.inputs)
        self.interval = int(config.get("interval", DEFAULT_INTERVAL))
        self.max_persons = int(config.get("max_persons", DEFAULT_MAX_PERSONS))
        self.score_threshold = float(config.get("score_threshold", 0.35))
        self.yolo_model = config.get("yolo_model")
        self.detector_mode = config.get("detector_mode") or "yolov8_pose"
        self.has_hmr = any(item.get("enabled", True) for item in self.inputs)
        self.has_yolo = bool(self.yolo_model) and self.has_hmr

        self.persons = [0] * self.n
        self.analyses = [0] * self.n
        self.frames = [0] * self.n
        self._yolo_seen = [OrderedDict() for _ in range(self.n)]
        self._yolo_lock = threading.Lock()
        self._hud_last_t = None
        self._hud_last_frames = [0] * self.n
        self.zoom = 0
        self.pipeline = None
        self.sel = None
        self.outputs = {}
        self.state = "starting"
        self.error = None
        self.loop = GLib.MainLoop()
        self.exit = threading.Event()
        self.profile = board_profile()
        self.pipeline_text = self.describe()

    def describe(self):
        p, c = self.profile, self.config
        g = 1
        while g * g < self.n:
            g += 1
        self.grid = g
        tw, th = OVERVIEW[0] // g // 2 * 2, OVERVIEW[1] // g // 2 * 2
        nv12 = "video/x-raw,format=NV12"
        is_v4l2 = p.get("BOARD_STACK") == "v4l2" or p.get("COMPOSER") == "compositor"
        enc_tpl = ENCODE_QTI if p["H264_ENC"] == "qtic2venc" else ENCODE_V4L2
        enc = {
            name: (
                f"{p['H264_ENC']} {enc_tpl.format(bitrate=rate)} ! h264parse config-interval=-1 "
                f"! video/x-h264,stream-format=byte-stream,alignment=au "
                f"! appsink name={name} sync=true max-buffers=4 drop=false emit-signals=true"
            )
            for name, rate in OUTPUTS.items()
        }

        parts = []
        if self.has_yolo:
            if self.detector_mode == "yolov8_pose":
                parts.append(
                    f"pandorayolov8posepreproc name=ypre interval={self.interval} ! {QUEUE} "
                    f'! pandorayolov8poseinfer name=yinf model="{self.yolo_model}" precision=w8a8 ! {QUEUE} '
                    f"! pandorayolov8posepost name=ypost score-threshold={self.score_threshold} "
                    f"max-detections={self.max_persons} post-messages=false"
                )
            else:
                parts.append(
                    f"pandorayolov5preproc name=ypre interval={self.interval} ! {QUEUE} "
                    f'! pandorayolov5infer name=yinf model="{self.yolo_model}" precision=w8a8 ! {QUEUE} '
                    f"! pandorayolov5post name=ypost class-id=0 score-threshold={self.score_threshold} post-messages=false"
                )
        if self.has_hmr:
            parts.append(
                f"pandorahmrpreproc name=hpre interval={self.interval} max-persons={self.max_persons} person-class-id=0 ! {QUEUE} "
                f'! pandorahmrinfer name=hinf model="{c["model"]}" precision={c["precision"]} ! {QUEUE} '
                f"! pandorahmrpost name=hpost max-detections={self.max_persons} post-messages=true"
            )

        pad_fmt = (
            (lambda i: f"sink_{i}::position=<{(i % g) * tw},{(i // g) * th}> sink_{i}::dimensions=<{tw},{th}>")
            if p["COMPOSER"] == "qtivcomposer"
            else (lambda i: f"sink_{i}::xpos={(i % g) * tw} sink_{i}::ypos={(i // g) * th} sink_{i}::width={tw} sink_{i}::height={th}")
        )
        bg = p.get("COMPOSER_BG") or "0"
        if is_v4l2:
            mix_caps = (
                f"{nv12},width={OVERVIEW[0]},height={OVERVIEW[1]},framerate=30/1,colorimetry=bt601 "
                f"! capssetter replace=true caps={nv12},width={OVERVIEW[0]},height={OVERVIEW[1]},framerate=30/1,colorimetry=bt601,interlace-mode=progressive"
            )
        else:
            mix_caps = f"{p['HW_CAPS']},width={OVERVIEW[0]},height={OVERVIEW[1]}"

        parts.append(
            f"{p['COMPOSER']} name=mix background={bg} {p['COMPOSER_OPTS']} "
            + " ".join(pad_fmt(i) for i in range(self.n))
            + f" ! {mix_caps} ! {QUEUE_LEAKY} ! {enc['overview']}"
        )
        zoom_caps = "video/x-raw,framerate=30/1,colorimetry=bt601" if is_v4l2 else "video/x-raw,framerate=30/1"
        parts.append(
            f"input-selector name=sel sync-streams=false ! capssetter caps={zoom_caps} ! {enc['zoom']}"
        )

        for i, item in enumerate(self.inputs):
            if item["kind"] == "file":
                src = (
                    f'multifilesrc name=src{i} loop=true '
                    f'caps="video/x-h264,stream-format=byte-stream,framerate={item["framerate"]}" '
                    "! h264parse ! identity sync=true"
                )
            elif item["kind"] == "rtsp":
                src = f"rtspsrc name=src{i} protocols=tcp latency=200 ! rtph264depay ! h264parse"
            else:
                src = f"rtmp2src name=src{i} ! flvdemux ! h264parse"

            in_q = LIVE_QUEUE if item["kind"] in ("rtsp", "rtmp") else QUEUE
            if not item.get("enabled", True):
                ai_chain = ""
            elif self.has_yolo:
                ai_chain = (
                    f"ypre.sink_{i} ypost.src_{i} ! {QUEUE} "
                    f"! hpre.sink_{i} hpost.src_{i} ! {QUEUE} ! pandoraoverlay ! "
                )
            else:
                ai_chain = f"hpre.sink_{i} hpost.src_{i} ! {QUEUE} ! pandoraoverlay ! "

            hud = (
                ""
                if is_v4l2
                else (
                    f'textoverlay name=hud{i} text="" halignment=right valignment=top '
                    'shaded-background=true font-desc="Sans, Bold 22" ! '
                )
            )
            parts.append(
                f"{src} ! {QUEUE} ! {p['H264_DEC']} ! {nv12} ! {in_q} ! {ai_chain}{hud}tee name=t{i} "
                f"t{i}. ! {QUEUE_LEAKY} ! mix.sink_{i} t{i}. ! {QUEUE_LEAKY} ! sel.sink_{i}"
            )
        return " ".join(parts)

    def on_stream(self, index):
        def probe_cb(pad, info):
            self.frames[index] += 1
            return Gst.PadProbeReturn.OK

        return probe_cb

    def on_yolo_out(self, index):
        """Record whether upstream YOLOv5s detected at least one person on this frame."""
        roi_api = GstVideo.video_region_of_interest_meta_api_get_type()

        def probe_cb(pad, info):
            try:
                buf = info.get_buffer()
                if buf is None:
                    return Gst.PadProbeReturn.OK
                roi_count = int(buf.get_n_meta(roi_api))
                pts = int(buf.pts)
                with self._yolo_lock:
                    seen = self._yolo_seen[index]
                    seen[pts] = roi_count
                    while len(seen) > 64:
                        seen.popitem(last=False)
            except Exception:
                pass
            return Gst.PadProbeReturn.OK

        return probe_cb

    def on_hmr_out(self, index):
        """Suppress HMR2 fallback skeleton on empty frames and drop duplicate raw YOLO boxes."""
        roi_api = GstVideo.video_region_of_interest_meta_api_get_type()

        def probe_cb(pad, info):
            try:
                buf = info.get_buffer()
                if buf is None or not buf.is_writable():
                    return Gst.PadProbeReturn.OK
                pts = int(buf.pts)
                with self._yolo_lock:
                    yolo_count = self._yolo_seen[index].get(pts)
                if yolo_count is None:
                    return Gst.PadProbeReturn.OK

                to_remove = []

                def _collect(buffer, meta):
                    if meta.info.api == roi_api:
                        if yolo_count == 0:
                            to_remove.append(meta)
                        else:
                            # Keep HMR2 ROIs (PandoraDrawing without upstream PoseEstimation); drop upstream ROIs
                            if hasattr(meta, "get_param") and (
                                meta.get_param("PandoraDrawing") is None
                                or meta.get_param("PoseEstimation") is not None
                            ):
                                to_remove.append(meta)
                    return True

                buf.foreach_meta(_collect)
                for meta in to_remove:
                    buf.remove_meta(meta)
                if yolo_count == 0:
                    self.persons[index] = 0
            except Exception:
                pass
            return Gst.PadProbeReturn.OK

        return probe_cb

    def size(self, index):
        tee = self.pipeline.get_by_name(f"t{index}") if self.pipeline is not None else None
        caps = tee.get_static_pad("sink").get_current_caps() if tee is not None else None
        if caps is None:
            return None
        s = caps.get_structure(0)
        return s.get_int("width")[1], s.get_int("height")[1]

    def select(self, index):
        if not 0 <= index < self.n:
            return "No such stream"
        current, wanted = self.size(self.zoom), self.size(index)
        if current and wanted and current != wanted:
            return (
                f"Stream {index + 1} is {wanted[0]}x{wanted[1]}; Zoom shows streams of "
                f"{current[0]}x{current[1]} only. Make it input 1 to zoom on streams of its size."
            )
        self.zoom = index
        GLib.idle_add(self._select, index)
        return None

    def _select(self, index):
        if self.sel is not None:
            self.sel.set_property("active-pad", self.sel.get_static_pad(f"sink_{index}"))
            event = GstVideo.video_event_new_upstream_force_key_unit(Gst.CLOCK_TIME_NONE, True, 0)
            self.pipeline.get_by_name("zoom").send_event(event)
        return False

    def set_interval(self, value):
        if not INTERVAL_MIN <= value <= INTERVAL_MAX:
            return f"Interval must be between {INTERVAL_MIN} and {INTERVAL_MAX}"
        if self.pipeline is None or self.state in ("stopped", "error"):
            return "The pipeline is not running"
        self.interval = int(value)
        GLib.idle_add(self._set_interval, self.interval)
        return None

    def _set_interval(self, value):
        if self.pipeline is not None:
            for name in ("hpre", "ypre"):
                elem = self.pipeline.get_by_name(name)
                if elem is not None:
                    elem.set_property("interval", value)
        return False

    def set_max_persons(self, value):
        if not MAX_PERSONS_MIN <= value <= MAX_PERSONS_MAX:
            return f"Max persons must be between {MAX_PERSONS_MIN} and {MAX_PERSONS_MAX}"
        if self.pipeline is None or self.state in ("stopped", "error"):
            return "The pipeline is not running"
        self.max_persons = int(value)
        GLib.idle_add(self._set_max_persons, self.max_persons)
        return None

    def _set_max_persons(self, value):
        if self.pipeline is not None:
            hpre = self.pipeline.get_by_name("hpre")
            if hpre is not None:
                hpre.set_property("max-persons", value)
            hpost = self.pipeline.get_by_name("hpost")
            if hpost is not None:
                hpost.set_property("max-detections", value)
        return False

    def set_score(self, value):
        if not 0.0 < value <= 1.0:
            return "Score threshold must be in (0, 1]"
        if self.pipeline is None or self.state in ("stopped", "error"):
            return "The pipeline is not running"
        self.score_threshold = float(value)
        if not self.has_yolo:
            return None
        GLib.idle_add(self._set_score, self.score_threshold)
        return None

    def _set_score(self, value):
        if self.pipeline is not None:
            ypost = self.pipeline.get_by_name("ypost")
            if ypost is not None:
                ypost.set_property("score-threshold", float(value))
        return False

    def _update_hud(self):
        if self.pipeline is None or self.state in ("stopped", "error"):
            return False
        now = time.monotonic()
        frames = list(self.frames)
        if self._hud_last_t is not None and self.state == "playing":
            dt = now - self._hud_last_t
            if dt > 0:
                for i, item in enumerate(self.inputs):
                    hud = self.pipeline.get_by_name(f"hud{i}")
                    if hud is None:
                        continue
                    fps = (frames[i] - self._hud_last_frames[i]) / dt
                    if item.get("enabled", True):
                        text = f"{fps:.1f} fps · {self.persons[i]}p · int={self.interval}"
                    else:
                        text = f"{fps:.1f} fps"
                    hud.set_property("text", text)
        self._hud_last_t = now
        self._hud_last_frames = frames
        return True

    def stop(self):
        self.exit.set()
        GLib.idle_add(self._stop)

    def _stop(self):
        if self.state != "error":
            self.state = "stopped"
        if self.pipeline is not None:
            self.pipeline.set_state(Gst.State.NULL)
        self.loop.quit()
        return False

    def on_message(self, bus, msg):
        if msg.type == Gst.MessageType.ELEMENT:
            body = msg.get_structure()
            if (
                body is not None
                and body.get_name() == "pandora-detections"
                and (msg.src is None or msg.src.get_name() == "hpost")
            ):
                ok_s, index = body.get_uint("stream")
                ok_c, count = body.get_uint("count")
                if ok_s and 0 <= index < self.n:
                    self.analyses[index] += 1
                    if ok_c:
                        if self.has_yolo:
                            ok_p, pts = body.get_uint64("pts")
                            with self._yolo_lock:
                                ycnt = self._yolo_seen[index].get(int(pts)) if ok_p else None
                            self.persons[index] = 0 if ycnt == 0 else int(count)
                        else:
                            self.persons[index] = int(count)
        elif msg.type == Gst.MessageType.ERROR:
            self.error = self.describe_error(msg)
            self.state = "error"
            GLib.idle_add(self._stop)
        elif (
            msg.type == Gst.MessageType.STATE_CHANGED
            and msg.src is self.pipeline
            and msg.parse_state_changed()[1] == Gst.State.PLAYING
        ):
            self.state = "playing"

    def describe_error(self, msg):
        err, _ = msg.parse_error()
        name = msg.src.get_name() if msg.src else "pipeline"
        note = " (supports up to 4 streams at a time)" if "Codec2" in err.message else ""
        return f"{name}: {err.message}{note}"

    def run(self, rtsp_port):
        Gst.init(None)
        server = GstRtspServer.RTSPServer()
        server.set_service(str(rtsp_port))
        self.outputs = {name: Output(server, name) for name in OUTPUTS}
        if server.attach(None) == 0:
            self.state, self.error = "error", f"RTSP port {rtsp_port} is in use"
            return

        self.pipeline = Gst.parse_launch(self.pipeline_text)
        for i, item in enumerate(self.inputs):
            loc = item["path"] if item["kind"] == "file" else item["url"]
            self.pipeline.get_by_name(f"src{i}").set_property("location", loc)

        self.sel = self.pipeline.get_by_name("sel")
        for name, output in self.outputs.items():
            sink = self.pipeline.get_by_name(name)
            output.sink = sink
            sink.connect("new-sample", output.on_sample)

        for i, item in enumerate(self.inputs):
            self.pipeline.get_by_name(f"t{i}").get_static_pad("sink").add_probe(
                Gst.PadProbeType.BUFFER, self.on_stream(i)
            )
            if self.has_yolo and item.get("enabled", True):
                ypost = self.pipeline.get_by_name("ypost")
                hpost = self.pipeline.get_by_name("hpost")
                ypad = ypost.get_static_pad(f"src_{i}") if ypost else None
                hpad = hpost.get_static_pad(f"src_{i}") if hpost else None
                if ypad is not None:
                    ypad.add_probe(Gst.PadProbeType.BUFFER, self.on_yolo_out(i))
                if hpad is not None:
                    hpad.add_probe(Gst.PadProbeType.BUFFER, self.on_hmr_out(i))

        bus = self.pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message", self.on_message)

        if self.pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
            message = bus.pop_filtered(Gst.MessageType.ERROR)
            self.state = "error"
            self.error = self.describe_error(message) if message else "The pipeline cannot start"
            self.pipeline.set_state(Gst.State.NULL)
            return

        GLib.timeout_add_seconds(1, self._update_hud)
        self.loop.run()

    def stats(self, system):
        outputs = {
            name: {"frames": o.frames, "bytes": o.bytes, "clients": len(o.sources)}
            for name, o in self.outputs.items()
        }
        return dict(
            system,
            state=self.state,
            error=self.error,
            grid=self.grid,
            zoom=self.zoom,
            interval=self.interval,
            max_persons=self.max_persons,
            score_threshold=self.score_threshold,
            detector_enabled=self.has_yolo,
            streams=[
                {
                    "name": item["name"],
                    "persons": self.persons[i],
                    "frames": self.frames[i],
                    "analyses": self.analyses[i],
                    "enabled": bool(item.get("enabled", True)),
                }
                for i, item in enumerate(self.inputs)
            ],
            outputs=outputs,
            overview_size=list(OVERVIEW),
            pipeline=self.pipeline_text,
        )


class System:
    """Per-core CPU load and memory usage from /proc."""

    def __init__(self):
        self.last = self.read()

    @staticmethod
    def read():
        cores = []
        with open("/proc/stat") as f:
            for line in f:
                if line.startswith("cpu"):
                    v = [int(x) for x in line.split()[1:8]]
                    cores.append((sum(v), v[3] + v[4]))
        return cores

    def sample(self):
        now = self.read()
        loads = [
            round(100 * ((t1 - t0) - (i1 - i0)) / (t1 - t0)) if t1 > t0 else 0
            for (t0, i0), (t1, i1) in zip(self.last, now)
        ]
        self.last = now
        mem = {}
        with open("/proc/meminfo") as f:
            for line in f:
                key, value = line.split(":", 1)
                mem[key] = int(value.split()[0]) * 1024
        rss = 0
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    rss = int(line.split()[1]) * 1024
        return {
            "cpu": loads[0],
            "cores": loads[1:],
            "memory": {
                "total": mem["MemTotal"],
                "used": mem["MemTotal"] - mem["MemAvailable"],
                "worker": rss,
            },
        }


def serve(worker, port):
    system = System()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _json(self, data, code=200):
            body = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if urlparse(self.path).path == "/stats":
                return self._json(worker.stats(system.sample()))
            return self._json({"error": "not found"}, 404)

        def do_POST(self):
            url = urlparse(self.path)
            qs = parse_qs(url.query)
            if url.path == "/select":
                error = worker.select(int(qs.get("i", ["0"])[0]))
                return self._json({"zoom": worker.zoom, "error": error}, 409 if error else 200)
            if url.path == "/interval":
                try:
                    val = int(qs.get("value", [""])[0])
                except ValueError:
                    return self._json({"error": "Invalid interval"}, 400)
                error = worker.set_interval(val)
                return self._json({"interval": worker.interval, "error": error}, 409 if error else 200)
            if url.path == "/max-persons":
                try:
                    val = int(qs.get("value", [""])[0])
                except ValueError:
                    return self._json({"error": "Invalid max_persons"}, 400)
                error = worker.set_max_persons(val)
                return self._json({"max_persons": worker.max_persons, "error": error}, 409 if error else 200)
            if url.path == "/score":
                try:
                    val = float(qs.get("value", [""])[0])
                except ValueError:
                    return self._json({"error": "Invalid score_threshold"}, 400)
                error = worker.set_score(val)
                return self._json(
                    {"score_threshold": worker.score_threshold, "error": error},
                    409 if error else 200,
                )
            if url.path == "/stop":
                worker.stop()
                return self._json({"state": "stopping"})
            return self._json({"error": "not found"}, 404)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def exit_with_server(worker):
    while os.read(0, 4096):
        pass
    worker.stop()
    time.sleep(5)
    os._exit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--port", type=int, help="control port on 127.0.0.1")
    parser.add_argument("--rtsp-port", type=int, default=8554)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--probe", nargs=2, metavar=("FILE", "OUT"))
    args = parser.parse_args()
    if args.probe:
        print(json.dumps(probe(*args.probe)))
        return

    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    target = 65536 if hard == resource.RLIM_INFINITY else min(65536, hard)
    if soft < target:
        resource.setrlimit(resource.RLIMIT_NOFILE, (target, hard))

    worker = Worker(json.loads(args.config.read_text()))
    serve(worker, args.port)
    threading.Thread(target=exit_with_server, args=(worker,), daemon=True).start()
    worker.run(args.rtsp_port)
    worker.exit.wait(600 if worker.state == "error" else 1)
    sys.exit(1 if worker.state == "error" else 0)


if __name__ == "__main__":
    main()

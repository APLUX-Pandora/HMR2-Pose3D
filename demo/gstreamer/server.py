"""HMR2-Pose3D GStreamer Web Demo: up to 4 video streams served as RTSP.

Runs up to 4 hardware-decoded video streams through the split three-element
chain (``pandorahmrpreproc -> pandorahmrinfer -> pandorahmrpost``) and
``pandoraoverlay``, optionally preceded by Pandora YOLOv5s W8A8 GStreamer
elements when installed and configured via ``--yolo-dir`` or
``PANDORA_YOLO_MODEL``. Outputs ``/overview`` and ``/zoom`` RTSP streams.
"""

from __future__ import annotations

import argparse
import atexit
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from flask import Flask, jsonify, request, send_from_directory

ROOT = Path(__file__).resolve().parent
DEMO = ROOT.parents[1]
VIDEOS = DEMO / "samples" / "videos"
MAX_STREAMS = 4
INTERVAL_MIN = 0
INTERVAL_MAX = 1000
DEFAULT_INTERVAL = 1
MAX_PERSONS_MIN = 1
MAX_PERSONS_MAX = 16
DEFAULT_MAX_PERSONS = 4
DEFAULT_SCORE = 0.35
NO_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _parse_int(value: Any, name: str, lo: int, hi: int, default: Optional[int] = None) -> int:
    if value is None:
        if default is None:
            raise ValueError(f"{name} is required")
        return default
    if type(value) is bool or isinstance(value, float):
        raise ValueError(f"{name} must be an integer")
    try:
        val = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be an integer") from None
    if not lo <= val <= hi:
        raise ValueError(f"{name} must be between {lo} and {hi}")
    return val


def _parse_score(value: Any, default: Optional[float] = DEFAULT_SCORE) -> float:
    if value is None:
        if default is None:
            raise ValueError("Score threshold is required")
        return default
    if type(value) is bool:
        raise ValueError("Score threshold must be a number")
    try:
        val = float(value)
    except (TypeError, ValueError):
        raise ValueError("Score threshold must be a number") from None
    if not 0.0 < val <= 1.0:
        raise ValueError("Score threshold must be in (0, 1]")
    return round(val, 3)


def _is_pose_model_dir(model_dir: Path) -> bool:
    if "pose" in model_dir.name.lower():
        return True
    meta_file = model_dir / "model.json"
    if meta_file.is_file():
        try:
            text = meta_file.read_text(encoding="utf-8", errors="ignore").lower()
            if "keypoint" in text or "yolov8" in text:
                return True
        except OSError:
            pass
    return False


def _resolve_yolo_dir(yolo_dir: Optional[Path]) -> Optional[Path]:
    if yolo_dir is not None:
        return yolo_dir.resolve()
    env_dir = os.environ.get("PANDORA_YOLO_MODEL", "").strip()
    if env_dir:
        return Path(env_dir).resolve()
    for base_name in ("upstream_models", "models"):
        for rel in ("yolov8s_pose", "yolov5s"):
            auto_dir = DEMO / base_name / rel
            if (auto_dir / "model.json").is_file():
                return auto_dir.resolve()
    return None


class VideoSession:
    """Manages demo/gstreamer/video_worker.py (system Python + GStreamer) for one session."""

    def __init__(
        self,
        model_dir: Path,
        precision: str,
        yolo_dir: Optional[Path],
        yolo_plugin_dir: Optional[Path],
        system_python: str,
        rtsp_port: int,
    ) -> None:
        self.model_dir = model_dir.resolve()
        self.precision = precision
        self.yolo_dir = _resolve_yolo_dir(yolo_dir)
        self.yolo_plugin_dir = yolo_plugin_dir.resolve() if yolo_plugin_dir else None
        self.python = system_python
        self.rtsp_port = rtsp_port
        self.work = Path(tempfile.mkdtemp(prefix="hmr2-gst-demo-"))
        self.uploads: Dict[str, Dict[str, Any]] = {}
        self.cache: Dict[str, Dict[str, Any]] = {}
        self.process: Optional[subprocess.Popen] = None
        self.port: Optional[int] = None
        self.lock = threading.Lock()
        self.reason, self.detector_info = self._check()
        atexit.register(self.close)

    def _env(self) -> Dict[str, str]:
        import pandora_runtime

        env = dict(os.environ)
        plugin_dirs = [str(DEMO / "gstreamer" / "plugins")]
        if self.yolo_plugin_dir and self.yolo_plugin_dir.is_dir():
            plugin_dirs.append(str(self.yolo_plugin_dir))
        if env.get("GST_PLUGIN_PATH"):
            plugin_dirs.append(env["GST_PLUGIN_PATH"])
        env["GST_PLUGIN_PATH"] = ":".join(plugin_dirs)

        runtime_dir = str(Path(pandora_runtime.__file__).resolve().parent)
        env["LD_LIBRARY_PATH"] = (
            runtime_dir + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
        )
        return env

    def _check(self) -> Tuple[Optional[str], Dict[str, Any]]:
        fallback_det = {
            "enabled": False,
            "mode": "fallback",
            "name": "none",
            "note": (
                "No upstream YOLOv8s-Pose GStreamer detector active; running HMR2-Pose3D "
                "in single-person centered-crop mode. Pass --yolo-dir (or PANDORA_YOLO_MODEL) "
                "with libgstpandorayolov8pose.so on GST_PLUGIN_PATH to enable multi-person detection."
            ),
        }
        try:
            probe = subprocess.run(
                [
                    self.python,
                    "-c",
                    (
                        "import json, gi; gi.require_version('Gst', '1.0'); "
                        "from gi.repository import Gst; Gst.init(None); "
                        "hmr = all(Gst.ElementFactory.find(e) for e in "
                        "('pandorahmrpreproc', 'pandorahmrinfer', 'pandorahmrpost', 'pandoraoverlay')); "
                        "yolov8_pose = all(Gst.ElementFactory.find(e) for e in "
                        "('pandorayolov8posepreproc', 'pandorayolov8poseinfer', 'pandorayolov8posepost')); "
                        "yolov5 = all(Gst.ElementFactory.find(e) for e in "
                        "('pandorayolov5preproc', 'pandorayolov5infer', 'pandorayolov5post')); "
                        "print(json.dumps({'hmr': hmr, 'yolov8_pose': yolov8_pose, 'yolov5': yolov5}))"
                    ),
                ],
                check=False,
                capture_output=True,
                text=True,
                env=self._env(),
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired):
            return (
                f"The GStreamer Web Demo needs PyGObject (python3-gi) in {self.python}.",
                fallback_det,
            )
        if probe.returncode != 0:
            return (
                f"The GStreamer Web Demo needs PyGObject (python3-gi) in {self.python}.",
                fallback_det,
            )
        try:
            caps = json.loads(probe.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            return (
                "Failed to inspect GStreamer plugins; run gstreamer/basics/01_check_env.sh.",
                fallback_det,
            )
        if not caps.get("hmr"):
            return (
                "HMR2 GStreamer elements cannot be loaded; run gstreamer/basics/01_check_env.sh.",
                fallback_det,
            )

        if self.yolo_dir is not None:
            is_pose = _is_pose_model_dir(self.yolo_dir)
            if not (self.yolo_dir / "model.json").is_file():
                fallback_det["note"] = (
                    f"Upstream detector model.json not found in {self.yolo_dir}; "
                    "falling back to single-person centered-crop mode."
                )
            elif is_pose and caps.get("yolov8_pose"):
                return None, {
                    "enabled": True,
                    "mode": "yolov8_pose",
                    "name": "YOLOv8s-Pose · w8a8",
                    "model": str(self.yolo_dir),
                    "note": "Multi-person upstream detector active (libgstpandorayolov8pose.so + YOLOv8s-Pose W8A8).",
                }
            elif not is_pose and caps.get("yolov5"):
                return None, {
                    "enabled": True,
                    "mode": "yolov5",
                    "name": "YOLOv5s · w8a8",
                    "model": str(self.yolo_dir),
                    "note": "Multi-person upstream detector active (libgstpandorayolov5.so + YOLOv5s W8A8).",
                }
            else:
                needed = "libgstpandorayolov8pose.so" if is_pose else "libgstpandorayolov5.so"
                fallback_det["note"] = (
                    f"Upstream detector model directory provided, but {needed} elements were not found "
                    "on GST_PLUGIN_PATH; falling back to single-person centered-crop mode."
                )
        return None, fallback_det

    def samples(self) -> List[str]:
        return sorted(p.name for p in VIDEOS.glob("*.mp4")) if VIDEOS.is_dir() else []

    def convert(self, source: Path, name: str) -> Dict[str, Any]:
        target = self.work / f"{uuid.uuid4().hex}.h264"
        out = subprocess.run(
            [self.python, str(ROOT / "video_worker.py"), "--probe", str(source), str(target)],
            check=False,
            capture_output=True,
            text=True,
            env=self._env(),
            timeout=180,
        )
        try:
            info = json.loads(out.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            raise ValueError("Could not read this video") from None
        if "error" in info:
            raise ValueError(info["error"])
        return dict(info, name=name, path=str(target))

    def sample(self, name: str) -> Dict[str, Any]:
        if name not in self.samples():
            raise ValueError(f"Unknown sample video {name}")
        if name not in self.cache:
            self.cache[name] = self.convert(VIDEOS / name, name)
        return self.cache[name]

    def upload(self, storage) -> Tuple[str, Dict[str, Any]]:
        source = self.work / f"upload-{uuid.uuid4().hex}.mp4"
        storage.save(source)
        try:
            entry = self.convert(source, Path(storage.filename or "upload.mp4").name)
        finally:
            source.unlink(missing_ok=True)
        key = uuid.uuid4().hex[:12]
        self.uploads[key] = entry
        return key, entry

    @staticmethod
    def url_input(url: str) -> Dict[str, Any]:
        url = url.strip()
        if any(ord(ch) < 32 or ord(ch) == 127 or ch in "\"'\\!" for ch in url):
            raise ValueError("Stream address contains unsupported characters")
        if re.fullmatch(r"rtsp://[^\s\"'\\!]+", url):
            return {"name": url, "kind": "rtsp", "url": url}
        if re.fullmatch(r"rtmp://[^/\s\"'\\!]+/[^/\s\"'\\!]+/[^/\s\"'\\!]+", url):
            return {"name": url, "kind": "rtmp", "url": url}
        if url.startswith("rtmp://"):
            raise ValueError("RTMP addresses need an application and stream name: rtmp://host/app/stream")
        raise ValueError(f"Use an rtsp:// or rtmp:// address: {url}")

    def start(self, spec: Dict[str, Any]) -> None:
        inputs: List[Dict[str, Any]] = []
        for item in spec.get("inputs", []):
            kind = item.get("type")
            value = str(item.get("value", ""))
            enabled = bool(item.get("enabled", True))
            if kind == "sample":
                entry = dict(self.sample(value), kind="file")
            elif kind == "upload":
                if value not in self.uploads:
                    raise ValueError("An uploaded video is no longer available; upload it again")
                entry = dict(self.uploads[value], kind="file")
            elif kind == "url":
                entry = self.url_input(value)
            else:
                continue
            entry["enabled"] = enabled
            inputs.append(entry)

        if not 1 <= len(inputs) <= MAX_STREAMS:
            raise ValueError(f"Choose 1 to {MAX_STREAMS} inputs")

        interval = _parse_int(spec.get("interval"), "Interval", INTERVAL_MIN, INTERVAL_MAX, DEFAULT_INTERVAL)
        max_persons = _parse_int(
            spec.get("max_persons"), "Max persons", MAX_PERSONS_MIN, MAX_PERSONS_MAX, DEFAULT_MAX_PERSONS
        )
        score = _parse_score(spec.get("score_threshold"), DEFAULT_SCORE)

        config: Dict[str, Any] = {
            "inputs": inputs,
            "model": str(self.model_dir),
            "precision": self.precision,
            "interval": interval,
            "max_persons": max_persons,
            "score_threshold": score,
            "yolo_model": self.detector_info.get("model") if self.detector_info.get("enabled") else None,
            "detector_mode": self.detector_info.get("mode") if self.detector_info.get("enabled") else None,
        }

        with self.lock:
            self._stop()
            cfg_path = self.work / "session.json"
            cfg_path.write_text(json.dumps(config))
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                self.port = sock.getsockname()[1]
            self.process = subprocess.Popen(
                [
                    self.python,
                    str(ROOT / "video_worker.py"),
                    "--port",
                    str(self.port),
                    "--rtsp-port",
                    str(self.rtsp_port),
                    "--config",
                    str(cfg_path),
                ],
                env=self._env(),
                cwd=str(DEMO),
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )

        for _ in range(60):
            if self.stats() is not None:
                return
            time.sleep(0.2)
        raise RuntimeError("The video worker did not start")

    def _call(self, method: str, path: str, timeout: float = 3.0, *, port: Optional[int] = None):
        if port is None:
            with self.lock:
                if self.process is None:
                    return None
                port = self.port
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method)
        try:
            with NO_PROXY.open(req, timeout=timeout) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as exc:
            try:
                return json.load(exc)
            except ValueError:
                return None
        except (urllib.error.URLError, OSError, ValueError):
            return None

    def stats(self):
        with self.lock:
            proc, port = self.process, self.port
        if proc is None:
            return None
        data = self._call("GET", "/stats", port=port)
        if data is None and proc.poll() is not None:
            with self.lock:
                if self.process is proc:
                    self.process = None
        return data

    def select(self, index: int):
        return self._call("POST", f"/select?i={int(index)}")

    def set_interval(self, value: Any):
        val = _parse_int(value, "Interval", INTERVAL_MIN, INTERVAL_MAX)
        return self._call("POST", f"/interval?value={val}")

    def set_max_persons(self, value: Any):
        val = _parse_int(value, "Max persons", MAX_PERSONS_MIN, MAX_PERSONS_MAX)
        return self._call("POST", f"/max-persons?value={val}")

    def set_score(self, value: Any):
        val = _parse_score(value, default=None)
        return self._call("POST", f"/score?value={val}")

    def _stop(self) -> None:
        proc, port = self.process, self.port
        self.process, self.port = None, None
        if proc is not None:
            self._call("POST", "/stop", port=port)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            if proc.stdin:
                proc.stdin.close()

    def stop(self) -> None:
        with self.lock:
            self._stop()

    def close(self) -> None:
        self.stop()
        shutil.rmtree(self.work, ignore_errors=True)


def make_app(video: VideoSession) -> Flask:
    app = Flask(__name__, static_folder=str(ROOT / "static"))
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024

    @app.get("/")
    def index():
        return send_from_directory(ROOT / "static", "index.html")

    @app.get("/api/video/info")
    def video_info():
        return jsonify(
            available=video.reason is None,
            reason=video.reason,
            samples=video.samples(),
            max_streams=MAX_STREAMS,
            rtsp_port=video.rtsp_port,
            running=video.stats() is not None,
            model={"name": "hmr2", "precision": video.precision},
            detector=video.detector_info,
            defaults={
                "interval": DEFAULT_INTERVAL,
                "max_persons": DEFAULT_MAX_PERSONS,
                "score_threshold": DEFAULT_SCORE,
            },
        )

    @app.post("/api/video/upload")
    def video_upload():
        if video.reason:
            return jsonify(error=video.reason), 503
        storage = request.files.get("video")
        if storage is None or not storage.filename:
            return jsonify(error="Choose an mp4 file."), 400
        try:
            key, entry = video.upload(storage)
        except (ValueError, subprocess.TimeoutExpired) as exc:
            msg = str(exc) if isinstance(exc, ValueError) else "Reading the video took too long."
            return jsonify(error=msg), 400
        return jsonify(
            id=key,
            name=entry["name"],
            width=entry["width"],
            height=entry["height"],
            seconds=entry["seconds"],
        )

    @app.post("/api/video/start")
    def video_start():
        if video.reason:
            return jsonify(error=video.reason), 503
        try:
            video.start(request.get_json(force=True, silent=True) or {})
        except (ValueError, subprocess.TimeoutExpired) as exc:
            msg = str(exc) if isinstance(exc, ValueError) else "Preparing the video took too long."
            return jsonify(error=msg), 400
        except RuntimeError as exc:
            return jsonify(error=str(exc)), 503
        return jsonify(ok=True)

    @app.post("/api/video/stop")
    def video_stop():
        video.stop()
        return jsonify(ok=True)

    @app.post("/api/video/select")
    def video_select():
        data = request.get_json(force=True, silent=True)
        data = data if isinstance(data, dict) else {}
        index = data.get("index", 0)
        if type(index) is bool or not isinstance(index, int):
            try:
                if type(index) is bool:
                    raise ValueError
                index = int(index)
            except (TypeError, ValueError):
                return jsonify(error="Stream index must be an integer"), 400
        result = video.select(index)
        if result is None:
            return jsonify(error="No video session"), 409
        return jsonify(result), (409 if result.get("error") else 200)

    @app.post("/api/video/interval")
    def video_interval():
        data = request.get_json(force=True, silent=True)
        data = data if isinstance(data, dict) else {}
        try:
            result = video.set_interval(data.get("interval"))
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        if result is None:
            return jsonify(error="No video session"), 409
        return jsonify(result), (409 if result.get("error") else 200)

    @app.post("/api/video/max-persons")
    def video_max_persons():
        data = request.get_json(force=True, silent=True)
        data = data if isinstance(data, dict) else {}
        try:
            result = video.set_max_persons(data.get("max_persons"))
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        if result is None:
            return jsonify(error="No video session"), 409
        return jsonify(result), (409 if result.get("error") else 200)

    @app.post("/api/video/score")
    def video_score():
        data = request.get_json(force=True, silent=True)
        data = data if isinstance(data, dict) else {}
        try:
            result = video.set_score(data.get("score_threshold"))
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        if result is None:
            return jsonify(error="No video session"), 409
        return jsonify(result), (409 if result.get("error") else 200)

    @app.get("/api/video/stats")
    def video_stats():
        data = video.stats()
        return jsonify(data) if data is not None else (jsonify(state="idle"), 200)

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="HMR2-Pose3D GStreamer Web Demo (multi-stream video)")
    parser.add_argument(
        "--model",
        type=Path,
        default=Path("models"),
        help="Path to the HMR2-Pose3D model directory (default: models)",
    )
    parser.add_argument("--precision", default="w8a16", help="Quantized precision variant (default: w8a16)")
    parser.add_argument(
        "--yolo-dir",
        "--pose-dir",
        dest="yolo_dir",
        type=Path,
        default=None,
        help="Optional path to upstream YOLOv8s-Pose W8A8 model directory (or set PANDORA_YOLO_MODEL)",
    )
    parser.add_argument(
        "--yolo-plugin-dir",
        "--pose-plugin-dir",
        dest="yolo_plugin_dir",
        type=Path,
        default=None,
        help="Optional directory containing libgstpandorayolov8pose.so (if not already on GST_PLUGIN_PATH)",
    )
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=51121)
    parser.add_argument(
        "--system-python",
        default="/usr/bin/python3",
        help="System Python with PyGObject GStreamer bindings",
    )
    parser.add_argument("--rtsp-port", type=int, default=8554, help="RTSP port for /overview and /zoom")
    args = parser.parse_args()

    if not (args.model / "models.json").is_file():
        parser.error(
            f"no models.json in {args.model}; download the model first (see README, Get the model)"
        )

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    video = VideoSession(
        args.model,
        args.precision,
        args.yolo_dir,
        args.yolo_plugin_dir,
        args.system_python,
        args.rtsp_port,
    )
    make_app(video).run(host=args.host, port=args.port, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()

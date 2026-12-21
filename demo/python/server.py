"""HMR2-Pose3D Python Web Demo: single-image 2D + 3D human pose estimation.

Uses the public ``pandora_hmr2_pose3d`` SDK on the device NPU. When the optional
upstream Pandora YOLOv8s-Pose W8A8 model (``pandora_yolov8_pose`` + model directory
via ``--yolo-dir`` or ``PANDORA_YOLO_MODEL``, or auto-discovered ``upstream_models/yolov8s_pose``)
is available, each detected person is estimated independently and frames with no
person return zero poses. Otherwise the demo gracefully falls back to single-person
centered-crop estimation and reports the fallback status in the UI.
"""

from __future__ import annotations

import argparse
import os
import signal
import sys
import threading
import time
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from flask import Flask, jsonify, request, send_from_directory
from pandora_hmr2_pose3d import HMR2Estimator, SMPL_24_JOINT_NAMES, SMPL_24_SKELETON_EDGES
from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parent
DEMO = ROOT.parents[1]
SAMPLES_DIR = DEMO / "samples" / "images"
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
MAX_PIXELS = 16_000_000
FORMATS = ("JPEG", "PNG", "WEBP")
DEFAULT_SCORE = 0.35


def _samples() -> List[str]:
    if not SAMPLES_DIR.is_dir():
        return []
    return sorted(
        p.name for p in SAMPLES_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXTS
    )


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


def _load_person_detector(yolo_dir: Optional[Path]) -> Tuple[Any, Dict[str, Any]]:
    """Try loading optional upstream YOLOv8s-Pose W8A8 (or YOLOv5s W8A8); never hardcode paths."""
    candidate = yolo_dir
    explicit = candidate is not None
    if candidate is None:
        env_dir = os.environ.get("PANDORA_YOLO_MODEL", "").strip()
        if env_dir:
            candidate = Path(env_dir)
            explicit = True
        else:
            for base_name in ("upstream_models", "models"):
                for rel in ("yolov8s_pose", "yolov5s"):
                    auto_dir = DEMO / base_name / rel
                    if (auto_dir / "model.json").is_file():
                        candidate = auto_dir
                        break
                if candidate is not None:
                    break

    if candidate is None:
        return None, {
            "enabled": False,
            "mode": "fallback",
            "name": "none",
            "note": (
                "No upstream person detector configured; using single-person centered crop. "
                "Download yolov8s_pose (w8a8) into upstream_models/yolov8s_pose or pass --yolo-dir "
                "with pandora_yolov8_pose installed to enable multi-person detection."
            ),
        }

    if not candidate.is_dir():
        return None, {
            "enabled": False,
            "mode": "fallback",
            "name": "none",
            "note": (
                f"Upstream detector model directory not found ({candidate}); "
                "falling back to single-person centered crop."
            ),
        }

    prefer_pose = _is_pose_model_dir(candidate)
    if prefer_pose:
        try:
            from pandora_yolov8_pose import PoseEstimationModel
        except ImportError:
            return None, {
                "enabled": False,
                "mode": "fallback",
                "name": "none",
                "note": (
                    "pandora_yolov8_pose is not installed; falling back to single-person centered crop. "
                    "Install pandora_yolov8_pose from APLUX-Pandora/YOLOv8-Pose to enable multi-person detection."
                ),
            }
        try:
            det = PoseEstimationModel.from_pretrained(str(candidate), precision="w8a8")
            return det, {
                "enabled": True,
                "mode": "yolov8_pose",
                "name": "YOLOv8s-Pose · w8a8",
                "note": "Multi-person detection enabled (Pandora YOLOv8s-Pose W8A8).",
            }
        except Exception as exc:
            prefix = "Failed to load YOLOv8s-Pose" if explicit else "Optional YOLOv8s-Pose unavailable"
            return None, {
                "enabled": False,
                "mode": "fallback",
                "name": "none",
                "note": f"{prefix} ({exc}); falling back to single-person centered crop.",
            }

    try:
        from pandora_yolov5 import ObjectDetectionModel
    except ImportError:
        return None, {
            "enabled": False,
            "mode": "fallback",
            "name": "none",
            "note": (
                "No upstream detector SDK installed; falling back to single-person centered crop. "
                "Install pandora_yolov8_pose with upstream_models/yolov8s_pose to enable multi-person detection."
            ),
        }

    try:
        det = ObjectDetectionModel.from_pretrained(str(candidate), precision="w8a8")
        return det, {
            "enabled": True,
            "mode": "yolov5",
            "name": "YOLOv5s · w8a8",
            "note": "Multi-person detection enabled (Pandora YOLOv5s W8A8).",
        }
    except Exception as exc:
        prefix = "Failed to load YOLOv5s detector" if explicit else "Optional YOLOv5s detector unavailable"
        return None, {
            "enabled": False,
            "mode": "fallback",
            "name": "none",
            "note": f"{prefix} ({exc}); falling back to single-person centered crop.",
        }


def _open_image(storage=None, sample: Optional[str] = None) -> np.ndarray:
    if sample is not None:
        if sample not in _samples():
            raise ValueError("Unknown sample image")
        source: Any = SAMPLES_DIR / sample
    else:
        source = BytesIO(storage.read())

    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    with Image.open(source) as raw:
        if raw.format not in FORMATS:
            raise ValueError("Use a JPEG, PNG or WebP image")
        rgb = ImageOps.exif_transpose(raw).convert("RGB")
        if rgb.width * rgb.height > MAX_PIXELS:
            raise ValueError("Image exceeds the 16 megapixel limit")
        return np.asarray(rgb, dtype=np.uint8)


def _parse_score(raw: Optional[str]) -> float:
    if raw is None or raw == "":
        return DEFAULT_SCORE
    try:
        val = float(raw)
    except (TypeError, ValueError):
        raise ValueError("Score threshold must be a number") from None
    if not 0.0 < val <= 1.0:
        raise ValueError("Score threshold must be in (0, 1]")
    return val


class PoseService:
    """Thread-safe wrapper around HMR2Estimator and optional YOLOv5s person detector."""

    def __init__(
        self,
        model_dir: Path,
        precision: str,
        yolo_dir: Optional[Path],
        max_persons: int,
    ) -> None:
        self.busy = threading.Lock()
        self.max_persons = max(1, min(int(max_persons), 16))
        self.hmr = HMR2Estimator.from_pretrained(str(model_dir), precision=precision)
        self.info = self.hmr.info
        self.detector, self.detector_info = _load_person_detector(yolo_dir)

    def describe_model(self) -> Dict[str, Any]:
        return {
            "name": self.info.name,
            "precision": self.info.precision,
            "input_size": [self.info.input_width, self.info.input_height],
            "num_joints": self.info.num_joints,
            "target": self.info.target,
        }

    def estimate(self, rgb: np.ndarray, score_threshold: float) -> Dict[str, Any]:
        h, w = rgb.shape[:2]
        bgr = rgb[:, :, ::-1].copy()
        t0 = time.perf_counter()
        yolo_ms = 0.0
        hmr_ms = 0.0

        if self.detector is not None:
            if self.detector_info.get("mode") == "yolov8_pose":
                det_res = self.detector(
                    rgb,
                    score_threshold=score_threshold,
                    max_detections=self.max_persons,
                )
                yolo_ms = float(det_res.inference_ms)
                boxes = [tuple(float(v) for v in b) for b in det_res.boxes]
                scores = [float(s) for s in det_res.det_scores]
            else:
                det_res = self.detector(
                    rgb,
                    score_threshold=score_threshold,
                    class_id=0,
                    max_detections=self.max_persons,
                )
                yolo_ms = float(det_res.inference_ms)
                boxes = [tuple(float(v) for v in b) for b in det_res.boxes]
                scores = [float(s) for s in det_res.scores]
            if boxes:
                poses = self.hmr.estimate(bgr, bboxes=boxes, scores=scores)
                hmr_ms = float(self.hmr.last_inference_ms)
            else:
                poses = []
            detector_used = True
        else:
            poses = self.hmr.estimate(bgr)
            hmr_ms = float(self.hmr.last_inference_ms)
            detector_used = False

        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        persons = []
        for idx, pose in enumerate(poses):
            persons.append({
                "id": idx + 1,
                "bbox": [round(float(v), 1) for v in pose.bbox],
                "score": round(float(pose.score), 3),
                "joints_2d": [[round(float(x), 1), round(float(y), 1)] for x, y in pose.joints_2d],
                "joints_3d": [
                    [round(float(x), 4), round(float(y), 4), round(float(z), 4)]
                    for x, y, z in pose.joints_3d
                ],
                "pred_cam": [round(float(v), 4) for v in pose.pred_cam],
                "pred_cam_t": [round(float(v), 4) for v in pose.pred_cam_t],
            })

        return {
            "width": w,
            "height": h,
            "detector_used": detector_used,
            "yolo_ms": round(yolo_ms, 2),
            "hmr_ms": round(hmr_ms, 2),
            "npu_ms": round(yolo_ms + hmr_ms, 2),
            "elapsed_ms": round(elapsed_ms, 1),
            "persons": persons,
        }

    def close(self) -> None:
        if self.detector is not None:
            try:
                self.detector.close()
            except Exception:
                pass
            self.detector = None
        if self.hmr is not None:
            try:
                self.hmr.close()
            except Exception:
                pass
            self.hmr = None


def make_app(service: PoseService) -> Flask:
    app = Flask(__name__, static_folder=str(ROOT / "static"))
    app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024

    @app.get("/")
    def index():
        return send_from_directory(ROOT / "static", "index.html")

    @app.get("/samples/<path:name>")
    def sample_file(name: str):
        if name not in _samples():
            return jsonify(error="Unknown sample image"), 404
        return send_from_directory(SAMPLES_DIR, name)

    @app.get("/api/info")
    def api_info():
        return jsonify(
            samples=_samples(),
            model=service.describe_model(),
            detector=service.detector_info,
            max_persons=service.max_persons,
            default_score=DEFAULT_SCORE,
            skeleton={
                "joints": list(SMPL_24_JOINT_NAMES),
                "edges": [[a, b] for a, b in SMPL_24_SKELETON_EDGES],
            },
        )

    @app.post("/api/estimate")
    def api_estimate():
        try:
            score = _parse_score(request.form.get("score_threshold"))
            files = request.files.getlist("image")
            sample = request.form.get("sample")
            if sample:
                rgb = _open_image(sample=sample)
            elif len(files) == 1 and files[0].filename:
                rgb = _open_image(files[0])
            else:
                return jsonify(error="Choose one image."), 400
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            msg = str(exc) if isinstance(exc, ValueError) else "Could not read this image."
            return jsonify(error=msg), 400

        if not service.busy.acquire(blocking=False):
            return jsonify(error="The estimator is busy; try again in a moment."), 409
        try:
            payload = service.estimate(rgb, score)
        except ValueError as exc:
            return jsonify(error=str(exc)), 400
        except RuntimeError:
            app.logger.exception("Pose estimation failed")
            return jsonify(error="Pose estimation failed. Please try again."), 503
        finally:
            service.busy.release()
        return jsonify(payload)

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="HMR2-Pose3D Python Web Demo (single image)")
    parser.add_argument(
        "--model",
        type=Path,
        default=Path("models"),
        help="Path to the HMR2-Pose3D model directory (default: models)",
    )
    parser.add_argument(
        "--precision",
        default="w8a16",
        help="Quantized precision variant (default: w8a16)",
    )
    parser.add_argument(
        "--yolo-dir",
        "--pose-dir",
        dest="yolo_dir",
        type=Path,
        default=None,
        help="Optional path to upstream YOLOv8s-Pose W8A8 model directory (or set PANDORA_YOLO_MODEL)",
    )
    parser.add_argument(
        "--max-persons",
        type=int,
        default=8,
        help="Maximum persons estimated per image when detector is enabled (default: 8)",
    )
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()

    if not (args.model / "models.json").is_file():
        parser.error(
            f"no models.json in {args.model}; download the model first (see README, Get the model)"
        )

    service = PoseService(args.model, args.precision, args.yolo_dir, args.max_persons)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        make_app(service).run(host=args.host, port=args.port, threaded=True, use_reloader=False)
    finally:
        service.close()


if __name__ == "__main__":
    main()

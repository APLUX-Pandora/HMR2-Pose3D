#!/usr/bin/env python3
"""Multi-person 3D human pose image/video example paired with published Pandora YOLOv5s W8A8."""
import argparse
import time
from pathlib import Path

import cv2
from pandora_hmr2_pose3d import HMR2Estimator, draw_pose_2d

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}


def process_frame(det, hmr, frame_bgr, conf: float, max_persons: int):
    frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    res = det(frame_rgb, score_threshold=conf, class_id=0, max_detections=max_persons)
    boxes = [tuple(float(v) for v in b) for b in res.boxes]
    scores = [float(s) for s in res.scores]
    if boxes:
        poses = hmr.estimate(frame_bgr, bboxes=boxes, scores=scores)
        vis = draw_pose_2d(frame_bgr, poses)
        return vis, len(poses), res.inference_ms, hmr.last_inference_ms
    return frame_bgr, 0, res.inference_ms, 0.0


def main():
    ap = argparse.ArgumentParser(
        description="Multi-person 3D human pose estimation paired with Pandora YOLOv5s W8A8."
    )
    ap.add_argument("--hmr-model", required=True, help="Path to HMR2 model directory")
    ap.add_argument("--yolo-model", required=True, help="Path to published Pandora YOLOv5s W8A8 model directory")
    ap.add_argument("--input", required=True, help="Input image or video path")
    ap.add_argument("--output", default="out_combo.mp4", help="Output image or video path")
    ap.add_argument("--conf", type=float, default=0.5, help="Person detection confidence threshold")
    ap.add_argument("--max-persons", type=int, default=4, help="Max persons per frame")
    ap.add_argument("--max-frames", type=int, default=0, help="Limit video frames processed (0 = all)")
    ap.add_argument("--lib", default=None, help="Optional path to libpandora_hmr2_pose3d.so")
    args = ap.parse_args()

    # Uses published Pandora YOLOv5 package (https://github.com/APLUX-Pandora/YOLOv5)
    from pandora_yolov5 import ObjectDetectionModel

    in_path = Path(args.input)
    if not in_path.is_file():
        raise FileNotFoundError(str(in_path))

    with ObjectDetectionModel.from_pretrained(args.yolo_model, precision="w8a8") as det, \
         HMR2Estimator(args.hmr_model, precision="w8a16", lib_path=args.lib) as hmr:
        if in_path.suffix.lower() in IMAGE_EXTS:
            frame_bgr = cv2.imread(str(in_path))
            if frame_bgr is None:
                raise ValueError(f"Cannot decode image: {in_path}")
            vis, n_poses, yolo_ms, hmr_ms = process_frame(
                det, hmr, frame_bgr, args.conf, args.max_persons
            )
            if not cv2.imwrite(args.output, vis):
                raise RuntimeError(f"Failed to write output image: {args.output}")
            print(
                f"Detected {n_poses} person(s) -> {args.output} | "
                f"YOLOv5s NPU={yolo_ms:.2f} ms, HMR2 NPU={hmr_ms:.2f} ms"
            )
            return

        cap = cv2.VideoCapture(str(in_path))
        if not cap.isOpened():
            raise ValueError(f"Cannot open video: {in_path}")
        writer = None
        frames = 0
        total_persons = 0
        yolo_ms = 0.0
        hmr_ms = 0.0
        t0 = time.perf_counter()
        try:
            fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
            w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            writer = cv2.VideoWriter(args.output, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
            if not writer.isOpened():
                raise RuntimeError(f"Failed to open output video writer: {args.output}")

            while True:
                ok, frame_bgr = cap.read()
                if not ok:
                    break
                vis, n_poses, y_ms, h_ms = process_frame(
                    det, hmr, frame_bgr, args.conf, args.max_persons
                )
                yolo_ms += y_ms
                hmr_ms += h_ms
                total_persons += n_poses
                writer.write(vis)
                frames += 1
                if args.max_frames > 0 and frames >= args.max_frames:
                    break
        finally:
            cap.release()
            if writer is not None:
                writer.release()

        elapsed = time.perf_counter() - t0

    avg_yolo = yolo_ms / max(frames, 1)
    avg_hmr = hmr_ms / max(frames, 1)
    e2e_fps = frames / max(elapsed, 1e-6)
    print(
        f"Processed {frames} frames ({total_persons} person poses) -> {args.output} | "
        f"YOLOv5s NPU avg={avg_yolo:.2f} ms, HMR2 NPU avg={avg_hmr:.2f} ms, E2E={e2e_fps:.1f} FPS"
    )


if __name__ == "__main__":
    main()

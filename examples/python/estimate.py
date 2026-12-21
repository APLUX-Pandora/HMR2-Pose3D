#!/usr/bin/env python3
"""Single-image 3D human pose estimation example (HMR2.0 ViT-Base)."""
import argparse

import cv2
from pandora_hmr2_pose3d import HMR2Estimator, draw_pose_2d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", required=True, help="Path to HMR2 model directory")
    ap.add_argument("--image", required=True, help="Input image path")
    ap.add_argument("--bbox", type=float, nargs=4, default=None, help="Optional bbox x1 y1 x2 y2")
    ap.add_argument("--output", default="out_pose3d.jpg", help="Output visualization path")
    ap.add_argument("--lib", default=None, help="Optional path to libpandora_hmr2_pose3d.so")
    args = ap.parse_args()

    img = cv2.imread(args.image)
    if img is None:
        raise FileNotFoundError(args.image)

    est_cm = (
        HMR2Estimator(args.model, lib_path=args.lib)
        if args.lib
        else HMR2Estimator.from_pretrained(args.model, precision="w8a16")
    )
    with est_cm as est:
        print(f"Loaded {est.info}")
        bboxes = [args.bbox] if args.bbox else None
        results = est.estimate(img, bboxes=bboxes)
        print(f"Estimated {len(results)} person(s) in {est.last_inference_ms:.2f} ms NPU")
        for i, r in enumerate(results):
            print(
                f"  [{i}] pred_cam={r.pred_cam.round(3)}, "
                f"betas[:4]={r.betas[:4].round(3)}, pelvis_3d={r.joints_3d[0].round(3)}"
            )
        vis = draw_pose_2d(img, results)
        cv2.imwrite(args.output, vis)
        print(f"Saved {args.output}")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Demonstrate all four Python SDK input types: file path, PIL.Image, NumPy BGR/RGB, and zero-copy NV12Image."""

from __future__ import annotations

import argparse
from pathlib import Path

import cv2
import numpy as np
from pandora_hmr2_pose3d import HMR2Estimator, NV12Image
from PIL import Image


def bgr_to_nv12_bt601(bgr: np.ndarray) -> NV12Image:
    """Convert an even-sized BGR image to packed NV12 (BT.601 limited range) for demonstration."""
    h, w = bgr.shape[:2]
    h &= ~1
    w &= ~1
    bgr = bgr[:h, :w]
    b = bgr[:, :, 0].astype(np.float32)
    g = bgr[:, :, 1].astype(np.float32)
    r = bgr[:, :, 2].astype(np.float32)
    y = np.clip(np.round(16.0 + 0.257 * r + 0.504 * g + 0.098 * b), 0, 255).astype(np.uint8)
    r2 = r.reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3))
    g2 = g.reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3))
    b2 = b.reshape(h // 2, 2, w // 2, 2).mean(axis=(1, 3))
    u = np.clip(np.round(128.0 - 0.148 * r2 - 0.291 * g2 + 0.439 * b2), 0, 255).astype(np.uint8)
    v = np.clip(np.round(128.0 + 0.439 * r2 - 0.368 * g2 - 0.071 * b2), 0, 255).astype(np.uint8)
    uv = np.empty((h // 2, w), dtype=np.uint8)
    uv[:, 0::2] = u
    uv[:, 1::2] = v
    packed = np.vstack([y, uv])
    return NV12Image(y=packed, width=w, height=h, color_space="bt601")


def main() -> None:
    ap = argparse.ArgumentParser(description="HMR2-Pose3D four-input demo (path, PIL, NumPy, NV12Image)")
    ap.add_argument("--model", default="models", help="Model directory containing models.json")
    ap.add_argument("--precision", default="w8a16", help="Quantized precision (default: w8a16)")
    ap.add_argument("--image", required=True, help="Path to an input image")
    args = ap.parse_args()

    img_path = Path(args.image)
    bgr = cv2.imread(str(img_path))
    if bgr is None:
        raise SystemExit(f"Cannot read image: {img_path}")
    h, w = bgr.shape[0] & ~1, bgr.shape[1] & ~1
    bgr = np.ascontiguousarray(bgr[:h, :w])
    rgb = np.ascontiguousarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
    pil_img = Image.fromarray(rgb)
    nv12_img = bgr_to_nv12_bt601(bgr)

    with HMR2Estimator(args.model, precision=args.precision) as est:
        p_path = est.estimate(img_path)[0]
        p_pil = est.estimate(pil_img)[0]
        p_bgr = est.estimate(bgr, color="bgr")[0]
        p_rgb = est.estimate(rgb, color="rgb")[0]
        p_nv12 = est.estimate(nv12_img)[0]

        diff_pil = float(np.max(np.abs(p_pil.joints_3d - p_rgb.joints_3d)))
        diff_bgr = float(np.max(np.abs(p_bgr.joints_3d - p_rgb.joints_3d)))
        diff_nv12 = float(np.max(np.abs(p_nv12.joints_3d - p_rgb.joints_3d)))
        print(f"path:  pelvis_3d={p_path.joints_3d[0].round(4).tolist()}")
        print(f"PIL:   max_abs_diff_vs_rgb={diff_pil:.6f} m")
        print(f"BGR:   max_abs_diff_vs_rgb={diff_bgr:.6f} m")
        print(f"NV12:  max_abs_diff_vs_rgb={diff_nv12:.6f} m")
        print(f"NPU:   {est.last_inference_ms:.2f} ms")


if __name__ == "__main__":
    main()

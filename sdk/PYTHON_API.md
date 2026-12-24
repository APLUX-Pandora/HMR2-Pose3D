# Python API

`pandora_hmr2_pose3d` · 3D human pose, SMPL body shape, and camera estimation on Qualcomm NPU.

## Quick start

```python
import cv2
from pandora_hmr2_pose3d import HMR2Estimator

with HMR2Estimator.from_pretrained("models", precision="w8a16") as est:
    img = cv2.imread("samples/images/bus_stop.jpg")
    poses = est.estimate(img)
    for p in poses:
        print(p.joints_2d.shape, p.joints_3d.shape, p.betas.shape)
    print(f"NPU: {est.last_inference_ms:.2f} ms")
```

## API overview

| Name | Signature | Returns | Purpose |
| --- | --- | --- | --- |
| `HMR2Estimator.from_pretrained` | `(model_dir, *, precision="w8a16", runtime=None)` | `HMR2Estimator` | Recommended loader for a local model folder |
| `HMR2Estimator` | `(model_dir, precision="w8a16", *, runtime=None, lib_path=None)` | `HMR2Estimator` | Direct constructor for a local model folder |
| `HMR2Estimator.estimate` | `(image, bboxes=None, scores=None, color="bgr")` | `List[Pose3DResult]` | Estimate 3D pose from path, PIL image, NumPy BGR/RGB, or `NV12Image` (multi-bbox runs batched NPU execution) |
| `HMR2Estimator.estimate_batch` | `(image, bboxes, scores=None, color="bgr")` | `List[Pose3DResult]` | Estimate 3D poses for multiple person boxes in one image via QNN Batch Multiplier |
| `HMR2Estimator.estimate_images_batch` | `(images, bboxes=None, scores=None, color="bgr")` | `List[Pose3DResult]` | Estimate 3D poses for multiple independent images (optional per-image bbox) via QNN Batch Multiplier |
| `HMR2Estimator.info` | property | `ModelInfo` | Read model input size, joint count, focal length, and active target |
| `HMR2Estimator.last_inference_ms` | property | `float` | Last native QNN NPU execution latency in milliseconds |
| `HMR2Estimator.close` | `()` | `None` | Release the model; safe to call twice |
| `NV12Image` | `(y, uv=None, width=0, height=0, y_stride=0, uv_stride=0, color_space="bt601")` | `NV12Image` | Zero-copy NV12 input wrapper for native YUV preprocessing |
| `draw_pose_2d` | `(image_bgr, results)` | `np.ndarray` | Draw projected 24-joint SMPL skeleton and bounding boxes on a BGR image |
| `version` | `(lib_path=None)` | `str` | Return the native SDK version string |

## Parameters

### `HMR2Estimator.estimate`

| Parameter | Type | Default | Range / unit | Meaning |
| --- | --- | --- | --- | --- |
| `image` | `str \| PathLike \| PIL.Image \| np.ndarray \| NV12Image` | required | image file, PIL image, `(H, W, 3)` `uint8`, or `NV12Image` | Input image |
| `bboxes` | `Optional[Sequence[Tuple[float, float, float, float]]]` | `None` | `[x1, y1, x2, y2]` pixels | Upstream person bounding boxes; when `None`, runs a centered `4:3` single-person crop |
| `scores` | `Optional[Sequence[float]]` | `None` | `[0.0, 1.0]` | Optional detection confidence scores aligned with `bboxes` |
| `color` | `str` | `"bgr"` | `"bgr"` or `"rgb"` | Channel order for NumPy `(H, W, 3)` arrays; ignored for file paths, PIL images, and `NV12Image` |

### `HMR2Estimator.estimate_images_batch`

| Parameter | Type | Default | Range / unit | Meaning |
| --- | --- | --- | --- | --- |
| `images` | `Sequence[ImageInput]` | required | 0 or more supported images | Independent input frames (automatically chunked in batches of up to 32 on NPU) |
| `bboxes` | `Optional[Sequence[Optional[Tuple[float, float, float, float]]]]` | `None` | `[x1, y1, x2, y2]` pixels per image | Optional per-image bounding boxes; `None` runs centered `4:3` crops |
| `scores` | `Optional[Sequence[float]]` | `None` | `[0.0, 1.0]` | Optional confidence scores aligned with `images` |
| `color` | `str` | `"bgr"` | `"bgr"` or `"rgb"` | Channel order for NumPy `(H, W, 3)` arrays |

### Supported input types

| Input type | Native path | When to use |
| --- | --- | --- |
| File path (`str` / `Path`) | Decoded once via Pillow (RGB) or OpenCV (BGR) | Quick scripts and single-image evaluation |
| `PIL.Image.Image` | Converted to contiguous RGB `uint8` | Pipelines already using Pillow |
| `np.ndarray` `(H, W, 3)` `uint8` | Zero-copy pointer to native `PHMR2_FORMAT_BGR` / `PHMR2_FORMAT_RGB` | OpenCV frames (`color="bgr"`) or RGB arrays (`color="rgb"`) |
| `NV12Image` | Zero-copy pointer to native `PHMR2_FORMAT_NV12` (NEON affine + YUV→RGB fused, no Python RGB conversion) | High-throughput camera and hardware decoder frames |

For fastest video/camera inference in Python, pass `NV12Image` directly so YUV→RGB conversion, affine crop, normalization, and quantization run fused in native ARM NEON without allocating a full-resolution RGB copy in Python. See `examples/python/estimate_four_inputs.py`.

## Results and cleanup

### `Pose3DResult`

| Field | Type | Meaning |
| --- | --- | --- |
| `bbox` | `np.ndarray` `(4,)` `float32` | Person bounding box `[x1, y1, x2, y2]` in source-image pixels |
| `score` | `float` | Person confidence score (`1.0` for centered single-person crop) |
| `global_orient` | `np.ndarray` `(1, 3, 3)` `float32` | Root orientation rotation matrix |
| `body_pose` | `np.ndarray` `(23, 3, 3)` `float32` | 23 SMPL body joint rotation matrices |
| `betas` | `np.ndarray` `(10,)` `float32` | SMPL body shape coefficients |
| `pred_cam` | `np.ndarray` `(3,)` `float32` | Weak-perspective camera `(scale, tx, ty)` with `scale > 0` |
| `pred_cam_t` | `np.ndarray` `(3,)` `float32` | Full-frame 3D camera translation `(Tx, Ty, Tz)` with `Tz > 0` |
| `joints_3d` | `np.ndarray` `(24, 3)` `float32` | 24 SMPL 3D joint coordinates in meters |
| `joints_2d` | `np.ndarray` `(24, 2)` `float32` | Projected 2D joint coordinates in source-image pixels |

### Errors

| Exception | When |
| --- | --- |
| `FileNotFoundError` | Native library, model directory, or image file cannot be found |
| `ValueError` | Invalid image shape, dtype, color format, `NV12Image` layout, or bounding box array |
| `RuntimeError` | Estimator already closed, missing SoC target, LMS authorization failure, or QNN backend execution error |

### Lifecycle

Use `HMR2Estimator` in a `with` block or call `close()` when finished. Calling `info` or `estimate()` after `close()` raises `RuntimeError`. Returned `Pose3DResult` arrays are owned by Python (`numpy.ndarray`) and remain valid after `close()`. Calling `close()` more than once is safe.

```python
est = HMR2Estimator.from_pretrained("models", precision="w8a16")
try:
    poses = est.estimate(img)
finally:
    est.close()
```

## Advanced

For multi-person scenes, pair `HMR2Estimator` with an upstream person detector such as `YOLOv5s` (`w8a8`, `class_id=0`, from `APLUX-Pandora/YOLOv5`) and pass `bboxes` / `scores` into `estimate()` (see `examples/python/estimate_yolov5_combo.py` in [examples](../examples/README.md)). For CPU affinity, QNN performance modes, priority, and NPU device selection, see [Runtime](RUNTIME_API.md).

# HMR2-Pose3D SDK

Loads the quantized HMR2.0 ViT-Base 3D human pose model on Qualcomm NPU and outputs 24 SMPL 3D/2D joints, body pose rotations, shape betas, and camera parameters.

## What's included

| Path | Content |
| --- | --- |
| `python/pandora_hmr2_pose3d/` | Python package (`from pandora_hmr2_pose3d import HMR2Estimator`) |
| `include/` | C header |
| `lib/` | Prebuilt native library with its QNN runtime |
| `SHA256SUMS` | Checksums of the shipped files |

## Install

In your application's activated Python 3.10–3.12 environment, from the Demo root:

```bash
python -m pip install sdk/wheels/pandora_runtime-*.whl
python -m pip install ./sdk
```

The device must pass `sudo lms check`. The SDK does not install LMS or drivers and does not download models; see [Get the model](../README.md#2-get-the-model).

## Usage

The snippets below use `opencv-python-headless` (`cv2`) to read images (not installed by the SDK itself; `estimate()` also accepts file paths, `PIL.Image`, NumPy arrays, or `NV12Image`).

**Single-person image (no upstream model):**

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

**Optional: Multi-person with upstream `YOLOv5s` (`w8a8`):**

Requires first installing `pandora_yolov5` from [APLUX-Pandora/YOLOv5](https://github.com/APLUX-Pandora/YOLOv5) into the active `.venv` and downloading the optional `yolov5s` (`w8a8`) model (see [Get the model](../README.md#2-get-the-model)).

```python
import cv2
from pandora_yolov5 import ObjectDetectionModel
from pandora_hmr2_pose3d import HMR2Estimator

with ObjectDetectionModel.from_pretrained("upstream_models/yolov5s", precision="w8a8") as det, \
     HMR2Estimator.from_pretrained("models", precision="w8a16") as hmr:
    frame_bgr = cv2.imread("samples/images/bus_stop.jpg")
    frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    det_res = det(frame_rgb, score_threshold=0.5, class_id=0, max_detections=4)
    bboxes = [tuple(map(float, b)) for b in det_res.boxes]
    scores = [float(s) for s in det_res.scores]
    poses = hmr.estimate(frame_bgr, bboxes=bboxes, scores=scores)
```

## Documentation

- [Python API](PYTHON_API.md)
- [Runtime API](RUNTIME_API.md)
- [C ABI](../docs/C_ABI.md)
- [Examples](../examples/README.md)
- [Licensing](../LICENSING.md)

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

```python
import cv2
from pandora_hmr2_pose3d import HMR2Estimator

with HMR2Estimator("models", precision="w8a16") as est:
    img = cv2.imread("samples/images/bus_stop.jpg")
    poses = est.estimate(img)
    for p in poses:
        print(p.pred_cam, p.betas.shape, p.joints_3d.shape, p.joints_2d.shape)
```

## Documentation

- [Python API](PYTHON_API.md)
- [Runtime API](RUNTIME_API.md)
- [C ABI](../docs/C_ABI.md)
- [Examples](../examples/README.md)
- [Licensing](../LICENSING.md)

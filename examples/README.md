# Examples

## Overview

| Example | What it shows |
| --- | --- |
| [python/estimate.py](python/estimate.py) | Single-image 3D human pose estimation and 2D skeleton visualization |
| [python/estimate_four_inputs.py](python/estimate_four_inputs.py) | Comparing all four input types: file path, `PIL.Image`, NumPy BGR/RGB, and zero-copy `NV12Image` |
| [python/estimate_yolov8_pose_combo.py](python/estimate_yolov8_pose_combo.py) | Multi-person 3D pose estimation on image or video paired with upstream `YOLOv8s-Pose` (`w8a8`) |

## Before you run

Complete [Install](../README.md#1-install) and [Get the model](../README.md#2-get-the-model). Run every command from the Demo root in the activated environment. Stop the Web Demo first; examples and the Web Demo share the NPU.

## Python examples

### estimate.py

Run 3D human pose estimation on a single image (centered crop or explicit bounding box) and save the projected 24-joint 2D skeleton overlay.

```bash
python examples/python/estimate.py --model models --image samples/images/bus_stop.jpg --output out_pose3d.jpg
```

| Option | Default | Meaning |
| --- | --- | --- |
| `--model` | required | Path to HMR2 model directory |
| `--image` | required | Input image path |
| `--bbox` | `None` | Optional person bounding box `x1 y1 x2 y2` |
| `--output` | `out_pose3d.jpg` | Output visualization image path |
| `--lib` | `None` | Optional explicit path to `libpandora_hmr2_pose3d.so` |

Output:

```text
Loaded ModelInfo(input_width=192, input_height=256, num_joints=24, focal_length=5000.0, scale_expand=1.2, name='hmr2', precision='w8a16', target='...')
Estimated 1 person(s) in 3.93 ms NPU
  [0] pred_cam=[0.864 0.012 -0.045], betas[:4]=[0.112 -0.234 0.056 -0.089], pelvis_3d=[0.000 0.000 0.000]
Saved out_pose3d.jpg
```

### estimate_four_inputs.py

Run the same frame through all four supported Python SDK input types (file path, `PIL.Image`, NumPy BGR/RGB, and zero-copy `NV12Image`) and compare their 3D joint outputs.

```bash
python examples/python/estimate_four_inputs.py --model models --image samples/images/bus_stop.jpg
```

| Option | Default | Meaning |
| --- | --- | --- |
| `--model` | `models` | Path to HMR2 model directory |
| `--precision` | `w8a16` | Quantized precision |
| `--image` | required | Input image path |

### estimate_yolov8_pose_combo.py (Optional)

Multi-person example combining upstream Pandora `YOLOv8s-Pose` (`w8a8`, from [APLUX-Pandora/YOLOv8-Pose](https://github.com/APLUX-Pandora/YOLOv8-Pose)) with `HMR2Estimator` on a video or single image, passing detected person `boxes` and `det_scores` into `HMR2Estimator.estimate()`.

**Prerequisites (optional, not installed by `requirements.txt`):**

1. Install the Pandora YOLOv8-Pose SDK (`pandora_yolov8_pose`) from [APLUX-Pandora/YOLOv8-Pose](https://github.com/APLUX-Pandora/YOLOv8-Pose) into the active `.venv`.
2. Download the published `yolov8s_pose` (`w8a8`) model into `upstream_models/yolov8s_pose` (see [Get the model](../README.md#2-get-the-model)).

Video input:

```bash
python examples/python/estimate_yolov8_pose_combo.py \
  --pose-model upstream_models/yolov8s_pose \
  --hmr-model models \
  --input samples/videos/duo_workout.mp4 \
  --output out_combo.mp4
```

Image input:

```bash
python examples/python/estimate_yolov8_pose_combo.py \
  --pose-model upstream_models/yolov8s_pose \
  --hmr-model models \
  --input samples/images/bus_stop.jpg \
  --output out_combo.jpg
```

| Option | Default | Meaning |
| --- | --- | --- |
| `--hmr-model` | `models` | Path to HMR2 model directory |
| `--pose-model` | `upstream_models/yolov8s_pose` | Path to published Pandora YOLOv8s-Pose W8A8 model directory |
| `--input` | required | Input image or video path |
| `--output` | `out_combo.mp4` | Output image or video path |
| `--conf` | `0.5` | Person detection confidence threshold |
| `--max-persons` | `4` | Maximum persons processed per frame |
| `--max-frames` | `0` | Limit video frames processed (`0` = all) |

Output (image):

```text
Detected 2 person(s) -> out_combo.jpg | YOLOv8s-Pose NPU=2.41 ms, HMR2 NPU=8.50 ms
```

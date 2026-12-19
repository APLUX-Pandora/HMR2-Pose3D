# Examples

## Overview

| Example | What it shows |
| --- | --- |
| [python/estimate.py](python/estimate.py) | Single-image 3D human pose estimation and 2D skeleton visualization |
| [python/estimate_four_inputs.py](python/estimate_four_inputs.py) | Comparing all four input types: file path, `PIL.Image`, NumPy BGR/RGB, and zero-copy `NV12Image` |
| [python/estimate_yolov5_combo.py](python/estimate_yolov5_combo.py) | Optional: multi-person 3D pose estimation on image or video paired with an upstream YOLOv5s person detector |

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

### estimate_yolov5_combo.py (Optional)

Optional multi-person example combining an upstream YOLOv5s person detector (`class_id=0`) with `HMR2Estimator` on a video or single image.

**Prerequisites (optional, not installed by `requirements.txt`):**

1. Install the Pandora YOLOv5 SDK (`pandora_yolov5`) from [APLUX-Pandora/YOLOv5](https://github.com/APLUX-Pandora/YOLOv5) into the active `.venv`.
2. Download the published Pandora YOLOv5s W8A8 model into `models/yolov5s` following that repository's Model Setup instructions.

Video input:

```bash
python examples/python/estimate_yolov5_combo.py \
  --yolo-model models/yolov5s \
  --hmr-model models \
  --input samples/videos/solo_dance.mp4 \
  --output out_combo.mp4
```

Image input:

```bash
python examples/python/estimate_yolov5_combo.py \
  --yolo-model models/yolov5s \
  --hmr-model models \
  --input samples/images/bus_stop.jpg \
  --output out_combo.jpg
```

| Option | Default | Meaning |
| --- | --- | --- |
| `--hmr-model` | required | Path to HMR2 model directory |
| `--yolo-model` | required | Path to published Pandora YOLOv5s W8A8 model directory |
| `--input` | required | Input image or video path |
| `--output` | `out_combo.mp4` | Output image or video path |
| `--conf` | `0.5` | Person detection confidence threshold |
| `--max-persons` | `4` | Maximum persons processed per frame |
| `--max-frames` | `0` | Limit video frames processed (`0` = all) |
| `--lib` | `None` | Optional explicit path to `libpandora_hmr2_pose3d.so` |

Output (video):

```text
Processed 250 frames (312 person poses) -> out_combo.mp4 | YOLOv5s NPU avg=4.20 ms, HMR2 NPU avg=4.95 ms, E2E=48.3 FPS
```

Output (image):

```text
Detected 2 person(s) -> out_combo.jpg | YOLOv5s NPU=4.15 ms, HMR2 NPU=7.82 ms
```

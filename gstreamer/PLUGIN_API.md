# GStreamer plugin API

`gstreamer/plugins/libgstpandorahmr.so` · elements `pandorahmrpreproc`, `pandorahmrinfer`, `pandorahmrpost` · Real-time 3D human pose, SMPL body shape, and weak-perspective camera estimation on Qualcomm NPU.

Back to the [GStreamer guide](README.md).

## Load the element

From the Demo root:

```bash
source gstreamer/setup_env.sh
gst-inspect-1.0 pandorahmrpreproc
gst-inspect-1.0 pandorahmrinfer
gst-inspect-1.0 pandorahmrpost
```

`pandorahmrinfer` loads the model during the `NULL -> READY` transition. If `model` is empty, the target SoC binary is missing, `device-id` is invalid, or `sudo lms check` fails, `pandorahmrinfer` posts a `GST_MESSAGE_ERROR` on the bus and refuses to start.

## Pads and caps

| Element | Pad | Direction | Caps |
| --- | --- | --- | --- |
| `pandorahmrpreproc` | `sink_%u` / `src` | sink (request) / src | `video/x-raw(memory:GBM), format=NV12; video/x-raw, format={ NV12, RGB, BGR }` → `application/x-pandora-hmr2-batch` |
| `pandorahmrinfer` | `sink` / `src` | sink / src | `application/x-pandora-hmr2-batch` → `application/x-pandora-hmr2-out` |
| `pandorahmrpost` | `sink` / `src_%u` | sink / src (request) | `application/x-pandora-hmr2-out` → `video/x-raw(memory:GBM), format=NV12; video/x-raw, format={ NV12, RGB, BGR }` |

Streams map 1-to-1 between `pandorahmrpreproc.sink_%u` and `pandorahmrpost.src_%u` (up to `max-batch`, hard limit 32). `pandorahmrpreproc` links the unified `pandora-vision` (`Pandora::VisionEgl`) EGL 1.5 + GLES 3.2 DMA-BUF NV12 zero-copy affine cropper across both QTI Adreno (`memory:GBM`) and mainline Mesa Freedreno (`v4l2h264dec` `GstDmabufMemory`), with automatic CPU NEON fallback (`Pandora::Vision`) for system-memory NV12/RGB/BGR frames and zero `LD_PRELOAD` required. Feed decoded `NV12` directly into `pandorahmrpreproc`; do not insert `videoconvert ! video/x-raw,format=RGB` before `pandorahmrpreproc`.

Straight-line serial pipeline fragment:

```bash
$H264_DEC ! video/x-raw,format=NV12 \
  ! queue ! pandorahmrpreproc \
  ! queue ! pandorahmrinfer model=models precision=w8a16 \
  ! queue ! pandorahmrpost ! ...
```

## Properties

### `pandorahmrpreproc`

| Property | Type | Default | Range | Applies | Meaning |
| --- | --- | --- | --- | --- | --- |
| `backend` | `string` | `"auto"` | `auto\|egl\|cpu` | at start | Preprocessing backend (`auto` uses `Pandora::VisionEgl` on DMA-BUF NV12 with CPU NEON fallback) |
| `batch-timeout-ms` | `uint` | `40` | `0..1000` | at start | Maximum wait in ms to assemble multi-stream batches |
| `max-batch` | `uint` | `32` | `1..32` | at start | Maximum concurrent `sink_%u` streams accepted |
| `max-persons` | `uint` | `4` | `1..16` | live | Maximum persons cropped per frame |
| `person-class-id` | `int` | `0` | `-1..1024` | live | Upstream `ObjectDetection` class-id treated as person (`-1` accepts all ROIs) |
| `interval` | `uint` | `0` | `0..1000` | live | Run inference every `interval + 1` frames (`0` = every frame; intermediate frames reuse cached poses) |
| `batches` | `uint64` | `0` | `>= 0` | read-only | Total preprocessed batches emitted |
| `egl-active` | `boolean` | `false` | `true/false` | read-only | `true` when `Pandora::VisionEgl` GPU preprocessing is active |

### `pandorahmrinfer`

| Property | Type | Default | Range | Applies | Meaning |
| --- | --- | --- | --- | --- | --- |
| `model` | `string` | `""` | non-empty path | at start | Path to the model directory containing `models.json` |
| `precision` | `string` | `"w8a16"` | `"w8a16"` | at start | Quantized precision variant |
| `device-id` | `uint` | `0` | `>= 0` | at start | Target NPU device ID forwarded to `pandora-runtime` (invalid IDs fail at start) |
| `performance-mode` | `string` | `"burst"` | `burst\|balanced\|...` | at start | QNN HTP performance mode |
| `priority` | `string` | `"normal"` | `low\|normal\|normal_high\|high` | at start | QNN HTP execution priority |
| `batches` | `uint64` | `0` | `>= 0` | read-only | Total batches executed on NPU |
| `last-inference-ms` | `double` | `0.0` | `>= 0.0` | read-only | Last batch NPU execution latency in ms |

### `pandorahmrpost`

| Property | Type | Default | Range | Applies | Meaning |
| --- | --- | --- | --- | --- | --- |
| `max-detections` | `uint` | `4` | `1..16` | live | Maximum persons emitted per frame |
| `attach-meta` | `boolean` | `true` | `true/false` | live | Attach `GstPandoraPose3DMeta`, `ObjectDetection`, and `PandoraDrawing` metadata |
| `post-messages` | `boolean` | `false` | `true/false` | live | Post `pandora-detections` element messages on the bus |
| `frames` | `uint64` | `0` | `>= 0` | read-only | Total output frames pushed |

Properties marked **at start** take effect during state transition (`NULL -> READY` / `READY -> PAUSED`). Properties marked **live** are protected by internal locks and apply from the next frame while `PLAYING`. Properties marked **read-only** expose runtime telemetry.

## Set properties

Pipeline description:

```bash
gst-launch-1.0 ... \
  ! pandorahmrpreproc backend=auto interval=0 max-persons=4 person-class-id=0 \
  ! queue ! pandorahmrinfer model=models precision=w8a16 device-id=0 \
  ! queue ! pandorahmrpost max-detections=4 attach-meta=true ! ...
```

C:

```c
g_object_set(pre, "backend", "auto", "interval", 0, "max-persons", 4, NULL);
g_object_set(inf, "model", "models", "precision", "w8a16", "device-id", 0, NULL);
g_object_set(post, "max-detections", 4, "attach-meta", TRUE, NULL);
```

Python:

```python
pre.set_property("backend", "auto")
pre.set_property("interval", 0)
inf.set_property("model", "models")
inf.set_property("device-id", 0)
post.set_property("max-detections", 4)
```

## Keypoints

`GstPandoraPose3DMeta` outputs 24 SMPL joints in the standard order exposed by `phmr2_joint_name(0..23)` and `SMPL_24_JOINT_NAMES`:
`pelvis`, `left_hip`, `right_hip`, `spine1`, `left_knee`, `right_knee`, `spine2`, `left_ankle`, `right_ankle`, `spine3`, `left_foot`, `right_foot`, `neck`, `left_collar`, `right_collar`, `head`, `left_shoulder`, `right_shoulder`, `left_elbow`, `right_elbow`, `left_wrist`, `right_wrist`, `left_hand`, `right_hand`.

## Outputs

When `attach-meta=true`, `pandorahmrpost` attaches two complementary metadata records to each output `GstBuffer`:

1. `GstPandoraPose3DMeta` (API type `GstPandoraPose3DMetaAPI`):
   - `num_persons`: number of estimated persons (`0..16`)
   - `persons[i].bbox`: `phmr2_bbox_t` (`x1, y1, x2, y2` in pixels)
   - `persons[i].score`: `float` detection confidence (`1.0` in centered-crop fallback)
   - `persons[i].pose`: `phmr2_pose3d_t` (`global_orient[9]`, `body_pose[207]`, `betas[10]`, `pred_cam[3]`, `pred_cam_t[3]`, `joints_3d[72]`, `joints_2d[48]`)
2. `GstVideoRegionOfInterestMeta` with `ObjectDetection` (`label`, `confidence`, `class-id`, `color`) and `PandoraDrawing` (`version=1`, 24 projected 2D joints, 23 SMPL skeleton edges) so downstream `pandoraoverlay` can draw boxes and 2D skeletons directly on NV12 frames.

When `post-messages=true`, `pandorahmrpost` posts a `pandora-detections` bus message per frame with `stream`, `pts`, and `count`. See [examples/04_read_results/read_results.c](examples/04_read_results/read_results.c) and [examples/04_read_results/read_results.py](examples/04_read_results/read_results.py).

## How it works

- **Three-stage pipelined serial execution**: `pandorahmrpreproc` (dedicated GPU thread using `Pandora::VisionEgl` / CPU NEON fallback and a reusable `GstBufferPool`) → `queue` → `pandorahmrinfer` (batched NPU execution via `phmr2_estimate_cropped_batch` using QNN Batch Multiplier across all valid person ROIs in the batch) → `queue` → `pandorahmrpost` (stateless demux and metadata attachment).
- **Upstream ROI interop and single-person fallback**: when an upstream detector (such as `pandorayolov5preproc` / `pandorayolov5infer` / `pandorayolov5post` with `yolov5s` `w8a8` and `class-id=0`) attaches `GstVideoRegionOfInterestMeta`, `pandorahmrpreproc` filters ROIs by `person-class-id` (or `label="person"`), sorts by confidence, and crops up to `max-persons` boxes; when no ROI is present, it falls back to a centered `4:3` single-person crop.
- **Strict frame-to-pose synchronization**: original frames travel alongside batch metadata without `tee` or `metamux`. For live RTSP streams, place `queue max-size-buffers=1 leaky=downstream` before `pandorahmrpreproc` and use `interval` to trade NPU load for full frame-rate passthrough.

## Errors and limits

| Situation | What happens |
| --- | --- |
| No valid device license | `pandorahmrinfer` fails in `NULL -> READY` and posts `GST_LIBRARY_ERROR_INIT` |
| Invalid `device-id` | `pandora_runtime_create` rejects the ID and `pandorahmrinfer` fails to start |
| Missing `model` property or target SoC binary | `pandorahmrinfer` posts an error naming the detected SoC and found targets |
| More than `max-batch` streams requested | `pandorahmrpreproc` refuses additional `sink_%u` pad requests |

Board-level hardware decoder, encoder, and composer limits are documented in [basics/README.md](basics/README.md).

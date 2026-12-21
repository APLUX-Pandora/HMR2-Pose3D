# GStreamer

`pandorahmrpreproc`, `pandorahmrinfer`, and `pandorahmrpost` add real-time 3D human pose estimation to video pipelines on the board. Place the three-element chain after the board's hardware decoder (and optionally after an upstream person detector that attaches `GstVideoRegionOfInterestMeta`) to run HMR2.0 on the NPU and attach `GstPandoraPose3DMeta` plus `PandoraDrawing` skeleton metadata to each frame, then draw overlays with `pandoraoverlay`.

## Quick start

Decode a video file, run 3D human pose estimation on the NPU, draw boxes and skeletons with `pandoraoverlay`, encode the result and serve it as an RTSP stream from the board. Then watch it on your computer.

```text
video file ─► hardware decoder ─► pandorahmrpreproc ─► queue ─► pandorahmrinfer (NPU) ─► queue ─► pandorahmrpost ─► pandoraoverlay ─► hardware encoder ─► RTSP stream
                                   NV12 EGL/CPU crop              HMR2.0 ViT-Base                  Pose3D + ROI      box + 24-joint
```

On the board, from the Demo root, after [Install](../README.md#1-install) and [Get the model](../README.md#2-get-the-model):

```bash
source gstreamer/setup_env.sh          # makes the elements loadable
gstreamer/examples/01_quick_start.sh   # serves the result as an RTSP stream
```

It prints the stream's address:

```text
Serving rtsp://<board-ip>:8554/pose3d (Ctrl-C to stop)
```

On your computer, open that address in VLC (**Media › Open Network Stream**) or with ffplay:

```bash
ffplay -rtsp_transport tcp rtsp://<board-ip>:8554/pose3d
```

Open the stream in one player at a time. Pass your own MP4 file as the first argument (`gstreamer/examples/01_quick_start.sh /path/to/video.mp4`). Press `Ctrl-C` on the board to stop it.

### The pipeline

This is the pipeline in `01_quick_start.sh`. `gst-rtsp-server` runs it when a player connects:

```text
filesrc ! qtdemux ! h264parse                                  # read H.264 bitstream from MP4
  ! $H264_DEC ! $HW_CAPS                                       # hardware decode to NV12 (GBM/DMA-BUF)
  ! queue ! pandorahmrpreproc backend=auto interval=0          # EGL/CPU affine crop into pooled batch buffer
  ! queue ! pandorahmrinfer model=models precision=w8a16       # 3D human pose estimation on NPU
  ! queue ! pandorahmrpost max-detections=4                    # demux and attach Pose3D + ROI metadata
  ! pandoraoverlay                                             # draw person boxes and 24-joint SMPL skeletons
  ! queue ! $H264_ENC ! h264parse ! rtph264pay                 # hardware encode and packetize for RTSP
```

Feed hardware-decoded `NV12` directly into `pandorahmrpreproc`; do not insert `videoconvert ! video/x-raw,format=RGB` before it.

### Change the settings

| Element | Property | Default | Meaning |
| --- | --- | --- | --- |
| `pandorahmrpreproc` | `backend` | `"auto"` | `auto`, `egl`, or `cpu` preprocessing backend |
| `pandorahmrpreproc` | `interval` | `0` | Run inference every `interval + 1` frames (`0` = every frame) |
| `pandorahmrpreproc` | `max-persons` | `4` | Maximum persons cropped per frame (`1..16`) |
| `pandorahmrinfer` | `model` | `""` (required) | Path to the model directory containing `models.json` |
| `pandorahmrinfer` | `device-id` | `0` | Target NPU device ID |
| `pandorahmrpost` | `max-detections` | `4` | Maximum persons emitted per frame (`1..16`) |

The example scripts accept overrides via environment variables (`MODEL`, `PRECISION`, `MAX_PERSONS`, `INTERVAL`, `DEVICE_ID`, `PORT`). See [PLUGIN_API.md](PLUGIN_API.md) for every property, caps specification, and metadata layout.

## GStreamer basics

New to GStreamer or to the board's video elements? Start with the [GStreamer basics](basics/README.md): ten short steps without AI, each runnable in a minute. They cover hardware decoding and encoding, serving, pulling and pushing RTSP streams, combining streams into one view, snapshots, and running a pipeline from a C program. They are the same in every Pandora GStreamer Demo, and the examples below build on them.

## Examples

Advanced uses. Run them on the board from the Demo root, after `source gstreamer/setup_env.sh`.

| Example | What it does |
| --- | --- |
| [02 Many streams](#02-many-streams) | Decodes `N` videos in parallel through a shared three-element chain, draws overlays per stream, composes a grid and serves RTSP |
| [03 RTSP in and out](#03-rtsp-in-and-out) | Pulls a live RTSP stream through a leaky queue into the three-element chain |
| [04 Read the results](#04-read-the-results) | Reads `GstPandoraPose3DMeta` (C) or `pandora-detections` bus messages (Python) |
| [05 Input formats](#05-input-formats) | Compares `NV12 EGL`, `NV12 CPU`, and `RGB` input/backend paths |
| [06 YOLOv8s-Pose combo](#06-yolov8s-pose-combo) | Cascades upstream `pandorayolov8pose` (`yolov8s_pose` `w8a8`) ahead of HMR2-Pose3D for multi-person 3D pose RTSP streaming |

### 02 Many streams

```bash
N=2 INTERVAL=1 gstreamer/examples/02_many_streams.sh
```

Serves a 2x1 mosaic (or up to a 2x2 grid for `N=4`) at `rtsp://<board-ip>:8554/mosaic`. Adjust `N`, `INTERVAL`, and `MAX_PERSONS` according to your target NPU budget.

### 03 RTSP in and out

In one terminal, serve the sample video as a live RTSP source:

```bash
gstreamer/basics/05_rtsp_serve.sh samples/videos/solo_dance.mp4
```

In a second terminal:

```bash
source gstreamer/setup_env.sh
gstreamer/examples/03_rtsp_in_out.sh rtsp://127.0.0.1:8554/live
```

### 04 Read the results

Python (uses system Python with PyGObject `gi` bindings):

```bash
source gstreamer/setup_env.sh
/usr/bin/python3 gstreamer/examples/04_read_results/read_results.py --video samples/videos/solo_dance.mp4 --model models
```

C:

```bash
source gstreamer/setup_env.sh
source gstreamer/basics/profile.sh
gstreamer/examples/04_read_results/build.sh
gstreamer/examples/04_read_results/read_results samples/videos/solo_dance.mp4 models
```

### 05 Input formats

```bash
FORMAT=all gstreamer/examples/05_input_formats.sh
```

### 06 YOLOv8s-Pose combo

Cascade upstream `pandorayolov8posepreproc` / `pandorayolov8poseinfer` / `pandorayolov8posepost` (`yolov8s_pose` `w8a8`, from [APLUX-Pandora/YOLOv8-Pose](https://github.com/APLUX-Pandora/YOLOv8-Pose)) ahead of HMR2-Pose3D so each detected person gets an independent 3D SMPL pose:

```bash
source gstreamer/setup_env.sh
POSE_PLUGIN_DIR=/path/to/YOLOv8-Pose/gstreamer/plugins \
  POSE_MODEL=upstream_models/yolov8s_pose \
  gstreamer/examples/06_yolov8_pose_combo.sh samples/videos/duo_workout.mp4
```

## Requirements

GStreamer 1.20+ with the board's hardware video elements. You also need a device license: without a valid one (`sudo lms check`), `pandorahmrinfer` refuses to start and reports the authorization error. [basics/profile.sh](basics/profile.sh) auto-detects the board's decoder, encoder and composer.

## Documentation

- [PLUGIN_API.md](PLUGIN_API.md): elements, pads, properties, outputs, errors and limits
- [basics/README.md](basics/README.md): the GStreamer basics, with links to the official GStreamer and Qualcomm documentation and notes from our boards
- `plugins/`: `libgstpandorahmr.so` and `libgstpandoraoverlay.so`; `setup_env.sh` makes them loadable with the Pandora Runtime installed in the Demo's environment

# Web Demos

Follow [Install](../README.md#1-install) and [Get the model](../README.md#2-get-the-model). This repository provides two independent Web Demos under `demo/`:

| Demo | Path | Default Port | Launch command (from Demo root, in `.venv`) | Purpose |
| --- | --- | --- | --- | --- |
| Single image (Python SDK) | `demo/python/` | `8080` | `bash demo/python/run.sh --port 8080` | Single-image 2D + interactive 3D SMPL skeleton estimation using `.venv` and `pandora_hmr2_pose3d` (no GStreamer or `python3-gi`) |
| Multi-stream video (GStreamer) | `demo/gstreamer/` | `51121` | `bash demo/gstreamer/run.sh --port 51121` | Up to 4 hardware-decoded video streams (up to 2×2 grid) through `pandorahmrpreproc` / `pandorahmrinfer` / `pandorahmrpost` and `pandoraoverlay`, served as `/overview` and `/zoom` RTSP streams |

## Single image (`demo/python/`)

From the Demo root, in the activated `.venv`:

```bash
bash demo/python/run.sh --port 8080
```

Open `http://<device-ip>:8080/`, pick a sample image from `samples/images/` or upload a JPEG, PNG or WebP photo (up to 16 megapixels), then click **Estimate**.

- **2D + 3D view**: displays projected 24-joint SMPL skeletons on the input image alongside an interactive 3D SMPL skeleton canvas (click a person box or person chip to switch subjects; drag to rotate, scroll to zoom).
- **Score threshold and metrics**: adjust the person score threshold slider (when a person detector is enabled) and inspect per-request NPU and end-to-end latency.
- **Optional person detector**: download `yolov8s_pose` (`w8a8` from [APLUX-Pandora/YOLOv8-Pose](https://huggingface.co/APLUX-Pandora/YOLOv8-Pose)) into `upstream_models/yolov8s_pose` (or pass `--pose-dir <path>` / `--yolo-dir <path>` or set `PANDORA_YOLO_MODEL=<path>`) with `pandora_yolov8_pose` installed to enable multi-person detection and empty-frame suppression (frames with no person return 0 persons without drawing a fallback skeleton). Without a detector, the server falls back to single-person centered-crop estimation and notes the fallback status in the page.

## Multi-stream video (`demo/gstreamer/`)

From the Demo root, in the activated `.venv`:

```bash
bash demo/gstreamer/run.sh --port 51121
```

Open `http://<device-ip>:51121/`, choose up to 4 inputs (bundled sample videos in `samples/videos/` via **Fill 2** / **Fill 4**, uploaded H.264 MP4 files, or `rtsp://` / `rtmp://` streams), and click **Start**.

| RTSP Output | Content |
| --- | --- |
| `rtsp://<device-ip>:8554/overview` | All active streams in a grid (up to 2×2 for 4 streams), 1920×1080 |
| `rtsp://<device-ip>:8554/zoom` | The selected stream at its native resolution |

- **Live controls**: adjust **Interval**, **Max persons**, and **Score** while the pipeline is running without restarting the session, and monitor 60-second per-core CPU/memory charts alongside per-stream decoded FPS, analyses/s, and person counts (from `pandorahmrpost` `pandora-detections` bus messages).
- **Optional person detector**: download `yolov8s_pose` (`w8a8`) into `upstream_models/yolov8s_pose` (or pass `--pose-dir <path>` / `--yolo-dir <path>` or set `PANDORA_YOLO_MODEL`) with `libgstpandorayolov8pose.so` on `GST_PLUGIN_PATH` (or via `--pose-plugin-dir` / `--yolo-plugin-dir`) to cascade `pandorayolov8posepreproc` / `pandorayolov8poseinfer` / `pandorayolov8posepost` ahead of HMR2-Pose3D. Without it, the pipeline runs HMR2-Pose3D in single-person centered-crop mode and shows a fallback notice.
- **System Python**: `demo/gstreamer/video_worker.py` runs under `/usr/bin/python3` (which provides `python3-gi`); use `--system-python` to select another interpreter and `--rtsp-port` to change the RTSP port.

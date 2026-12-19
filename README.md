# HMR2-Pose3D

<p align="center">
  <a href="https://huggingface.co/APLUX-Pandora/HMR2-Pose3D"><img src="https://img.shields.io/badge/Hugging%20Face-HMR2--POSE3D-E3B800?style=for-the-badge&amp;logo=huggingface&amp;logoColor=FFD21E&amp;labelColor=555555" alt="Hugging Face: HMR2-Pose3D"></a>
  <a href="https://github.com/APLUX-Pandora/hmr2-pose3d-demo"><img src="https://img.shields.io/badge/GitHub-HMR2--POSE3D-000000?style=for-the-badge&amp;logo=github&amp;logoColor=white&amp;labelColor=555555" alt="GitHub: HMR2-Pose3D"></a>
</p>

Real-time 3D human pose, SMPL body shape, and weak-perspective camera estimation on edge Qualcomm NPU.

Based on [HMR2-Pose3D](https://github.com/nttcom/TruncHierVFM).

**Demo recording:** reserved for a post-release recording.

## 1. Install

Clone the Demo and enter its root directory:

```bash
git clone https://github.com/APLUX-Pandora/hmr2-pose3d-demo.git
cd hmr2-pose3d-demo
```

### Prepare the device

Use a compatible Linux device with Aidlux LMS and the required drivers, DSP firmware and BSP/FastRPC support. The SDK includes its QNN runtime libraries; no separate QNN installation or path configuration is required.

Check the activation:

```bash
sudo lms check
```

Continue only when it returns true.

Install the system packages the Demo needs:

```bash
sudo apt install python3-venv
```

### Install the Demo and SDK

Use Python 3.10–3.12. Create and activate the Demo environment, then install:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

This installs the SDK, the Web Demo and the Hugging Face CLI. To use only the SDK in your own application, see the [SDK installation](sdk/README.md#install).

## 2. Get the model

Download the shared files and one device target. The commands below use QCS8550; for another device, use the folder in the [targets table](docs/MODEL_SETUP.md#targets).

For a private model, run `hf auth login` first.

```bash
hf download APLUX-Pandora/HMR2-Pose3D --local-dir models --exclude "targets/*" --exclude "media/*" --exclude README.md --exclude .gitattributes
hf download APLUX-Pandora/HMR2-Pose3D --local-dir models --include "targets/qcs8550_qnn248/*"
```

## 3. Run the Web Demo

```bash
bash demo/python/run.sh --port 8080
bash demo/gstreamer/run.sh --port 51121
```

Open `http://<device-ip>:8080/` for single-image 2D + interactive 3D SMPL pose estimation, or `http://<device-ip>:51121/` for multi-stream GStreamer RTSP streaming. Stop either server with `Ctrl+C`. See the [Web Demo guide](demo/README.md).

## 4. Python Usage

In the same environment, from the Demo root:

```python
import cv2
from pandora_hmr2_pose3d import HMR2Estimator

with HMR2Estimator("models", precision="w8a16") as est:
    img = cv2.imread("samples/images/bus_stop.jpg")
    poses = est.estimate(img)
    for p in poses:
        print(p.pred_cam, p.betas.shape, p.joints_3d.shape, p.joints_2d.shape)
    print(f"NPU: {est.last_inference_ms:.2f} ms")
```

More in the [Python API](sdk/PYTHON_API.md) and [examples](examples/README.md).

## 5. GStreamer

`pandorahmrpreproc`, `pandorahmrinfer`, and `pandorahmrpost` add real-time 3D human pose estimation to video pipelines built from the board's hardware elements. Serve an RTSP stream from the sample video:

```bash
source gstreamer/setup_env.sh
gstreamer/examples/01_quick_start.sh   # prints rtsp://<device-ip>:8554/pose3d
```

Open the printed `rtsp://` address in VLC or ffplay on your computer. More in the [GStreamer guide](gstreamer/README.md): the pipeline, the GStreamer basics and advanced examples.

## Documentation

- [Web Demo guide](demo/README.md): single-image Python Web Demo and multi-stream GStreamer RTSP Web Demo
- [Model setup](docs/MODEL_SETUP.md): device requirements, targets, download and folder layout
- [Python API](sdk/PYTHON_API.md): every public class, method and parameter
- [Runtime API](sdk/RUNTIME_API.md): hardware affinity, QNN performance modes and device selection
- [C ABI](docs/C_ABI.md): native integration
- [Examples](examples/README.md): runnable Python examples
- [GStreamer guide](gstreamer/README.md): hardware-accelerated video pipelines and RTSP examples
- [GStreamer plugin API](gstreamer/PLUGIN_API.md): elements, pads, properties and metadata reference

## License

See [LICENSING.md](LICENSING.md), [NOTICE](NOTICE) and [LICENSES](LICENSES/).

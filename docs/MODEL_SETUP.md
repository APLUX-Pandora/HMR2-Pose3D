# Model setup

## Device requirements

- A compatible Linux device with Aidlux LMS (`sudo lms check` returns true), drivers, DSP firmware and BSP/FastRPC support.
- Python 3.10–3.12 in the Demo environment (see [Install](../README.md#1-install)).
- The SDK includes its QNN runtime libraries. Do not install QNN separately or set QNN paths.

## Targets

Pick the folder for your device's SoC:

| SoC | Target folder |
| --- | --- |
| QCS8550 | `qcs8550_qnn248` |
| QCS9075 | `qcs9075_qnn248` |
| QCS8625 | `qcs8625_qnn248` |
| QCS8275 | `qcs8275_qnn248` |

## Download

From the Demo root, in the activated environment, download the shared resources once and then one target:

```bash
hf download APLUX-Pandora/HMR2-Pose3D --local-dir models --exclude "targets/*" --exclude "media/*" --exclude README.md --exclude .gitattributes
hf download APLUX-Pandora/HMR2-Pose3D --local-dir models --include "targets/<target-folder>/*"
```

Run `hf auth login` first if the repository is private. Keep one target per model folder: to switch devices, move the old `targets/` folder out or download into a new folder.

For optional multi-person detection, download `yolov8s_pose` (`w8a8`) into a separate `upstream_models/` directory from [APLUX-Pandora/YOLOv8-Pose](https://huggingface.co/APLUX-Pandora/YOLOv8-Pose) (use lowercase `<soc>`: `qcs8550`, `qcs9075`, `qcs8625`, or `qcs8275`; keep `models/` for HMR2-Pose3D only):

```bash
hf download APLUX-Pandora/YOLOv8-Pose --local-dir upstream_models --include "yolov8s_pose/model.json" --include "yolov8s_pose/<soc>/w8a8/*"
```

## Folder layout

After the download, `models/` looks like this:

```text
models/
├── models.json
├── SHA256SUMS
└── targets/
    └── <target-folder>/
        └── hmr2.bin.aidem
```

The SDK reads `models.json`, checks that the shared resources and one complete target are present, and reports what is missing. `hf download` verifies each large file's checksum.

## Troubleshooting

| Message or symptom | What to do |
| --- | --- |
| License / LMS authorization error | Run `sudo lms check` and confirm it returns `true` before starting the SDK. |
| Model file or target SoC not found | Download the folder matching your SoC from the Targets table above into `models/`. |
| `libpandora_runtime.so.5` not found | Install the bundled runtime wheel with `python -m pip install sdk/wheels/pandora_runtime-*.whl`. |

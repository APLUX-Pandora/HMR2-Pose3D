# C ABI

`sdk/include/pandora_hmr2_pose3d.h` · `sdk/lib/libpandora_hmr2_pose3d.so` · Native C11/C99 interface for HMR2.0 3D human pose and shape estimation on Qualcomm NPU.

## Build and link

From the Demo root, compile against the shipped header and library; the library carries its QNN runtime:

First install the bundled `pandora_runtime` wheel into your active Python environment if you have not already run `pip install -r requirements.txt`:

```bash
python -m pip install sdk/wheels/pandora_runtime-*.whl
runtime_dir=$(python -c "import pathlib,pandora_runtime; print(pathlib.Path(pandora_runtime.__file__).parent)")
cc -std=c99 -I sdk/include your_app.c -L sdk/lib -L"$runtime_dir" -Wl,--no-as-needed -l:libpandora_runtime.so.5 -Wl,--as-needed -Wl,-rpath,"$runtime_dir" -lpandora_hmr2_pose3d -Wl,-rpath,'$ORIGIN/sdk/lib' -o your_app
```

## Lifecycle

```text
phmr2_open -> phmr2_model_info -> phmr2_estimate / phmr2_estimate_batch / phmr2_estimate_images_batch / phmr2_estimate_cropped(_batch) ... -> phmr2_close
```

If `phmr2_open` fails, no handle is created and the caller can inspect `phmr2_last_error()` and retry after fixing the configuration or model path. After `phmr2_close(model)`, the handle must not be used again; passing `NULL` to `phmr2_close` is a no-op.

## Functions

| Function | Purpose | Returns |
| --- | --- | --- |
| `phmr2_version` | Return the library version string | `const char *` |
| `phmr2_last_error` | Return the last thread-local error message | `const char *` |
| `phmr2_last_inference_ms` | Return the last QNN NPU execution latency in ms | `double` |
| `phmr2_open` | Load a model directory and initialize the NPU handle | `int` (`PHMR2_OK` or negative code) |
| `phmr2_model_info` | Query input dimensions, joint count, and target metadata | `int` |
| `phmr2_joint_name` | Return the SMPL joint name for index `0..23` | `const char *` |
| `phmr2_estimate` | Run 3D pose estimation for one person (or centered crop if `bbox == NULL`) | `int` |
| `phmr2_estimate_batch` | Run batched 3D pose estimation for `count` bounding boxes in one image via QNN Batch Multiplier (chunked by `PHMR2_MAX_BATCH = 32`) | `int` |
| `phmr2_estimate_images_batch` | Run batched 3D pose estimation for `count` independent images (with optional per-image `bboxes`) via QNN Batch Multiplier | `int` |
| `phmr2_estimate_cropped` | Run 3D pose estimation on a pre-cropped RGB24 buffer matching model input size | `int` |
| `phmr2_estimate_cropped_batch` | Run batched 3D pose estimation on `count` pre-cropped RGB24 buffers via QNN Batch Multiplier | `int` |
| `phmr2_close` | Release the model handle and backend resources | `void` |

## Error codes

| Code | Meaning | What the caller should do |
| --- | --- | --- |
| `PHMR2_OK` (`0`) | Operation succeeded | Continue normally |
| `PHMR2_INVALID_ARGUMENT` (`-1`) | Null pointer, unsupported format, or invalid dimensions | Validate inputs before calling |
| `PHMR2_MODEL_ERROR` (`-2`) | Missing model file, unsupported SoC target, or license error | Check model folder and `sudo lms check` |
| `PHMR2_BACKEND_ERROR` (`-3`) | QNN backend initialization or execution error | Inspect `phmr2_last_error()` and retry or reopen |
| `PHMR2_STATE_ERROR` (`-4`) | Handle not initialized or closed | Ensure `phmr2_open` succeeded before inference |
| `PHMR2_INTERNAL_ERROR` (`-5`) | Unexpected internal error | Log `phmr2_last_error()` and release handle |

## Threads and ownership

- `phmr2_last_error()` and `phmr2_last_inference_ms()` are thread-local.
- A single `phmr2_model_t *` handle serializes inference internally; do not call `phmr2_close()` concurrently with an active inference call on the same handle.
- The caller owns input `phmr2_image_t` buffers and output `phmr2_pose3d_t` structs. Strings inside `phmr2_model_info_t` remain valid until `phmr2_close()`.

## Example

A complete GStreamer C consumer reading `phmr2_pose3d_t` results is in [gstreamer/examples/04_read_results/read_results.c](../gstreamer/examples/04_read_results/read_results.c).

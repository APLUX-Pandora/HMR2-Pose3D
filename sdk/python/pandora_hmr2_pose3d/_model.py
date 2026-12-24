from __future__ import annotations

import ctypes
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional, Sequence, Tuple, Union

import numpy as np
from pandora_runtime import Runtime

SMPL_24_JOINT_NAMES: Tuple[str, ...] = (
    "pelvis", "left_hip", "right_hip", "spine1", "left_knee", "right_knee",
    "spine2", "left_ankle", "right_ankle", "spine3", "left_foot", "right_foot",
    "neck", "left_collar", "right_collar", "head", "left_shoulder", "right_shoulder",
    "left_elbow", "right_elbow", "left_wrist", "right_wrist", "left_hand", "right_hand",
)

SMPL_24_SKELETON_EDGES: Tuple[Tuple[int, int], ...] = (
    (0, 1), (0, 2), (0, 3),
    (1, 4), (4, 7), (7, 10),
    (2, 5), (5, 8), (8, 11),
    (3, 6), (6, 9), (9, 12), (12, 15),
    (9, 13), (13, 16), (16, 18), (18, 20), (20, 22),
    (9, 14), (14, 17), (17, 19), (19, 21), (21, 23),
)

PHMR2_OK = 0
PHMR2_INVALID_ARGUMENT = -1
PHMR2_MODEL_ERROR = -2
PHMR2_BACKEND_ERROR = -3
PHMR2_STATE_ERROR = -4
PHMR2_INTERNAL_ERROR = -5

FORMAT_RGB = 0
FORMAT_BGR = 1
FORMAT_NV12 = 2

COLOR_BT601 = 0
COLOR_BT709 = 1


class _Image(ctypes.Structure):
    _fields_ = [
        ("format", ctypes.c_int),
        ("width", ctypes.c_uint32),
        ("height", ctypes.c_uint32),
        ("data", ctypes.c_void_p),
        ("stride", ctypes.c_uint32),
        ("uv", ctypes.c_void_p),
        ("uv_stride", ctypes.c_uint32),
        ("color", ctypes.c_int),
    ]


class _BBox(ctypes.Structure):
    _fields_ = [
        ("x1", ctypes.c_float),
        ("y1", ctypes.c_float),
        ("x2", ctypes.c_float),
        ("y2", ctypes.c_float),
    ]


class _Pose3D(ctypes.Structure):
    _fields_ = [
        ("global_orient", ctypes.c_float * 9),
        ("body_pose", ctypes.c_float * (23 * 9)),
        ("betas", ctypes.c_float * 10),
        ("pred_cam", ctypes.c_float * 3),
        ("pred_cam_t", ctypes.c_float * 3),
        ("joints_3d", ctypes.c_float * (24 * 3)),
        ("joints_2d", ctypes.c_float * (24 * 2)),
    ]


class _ModelInfo(ctypes.Structure):
    _fields_ = [
        ("input_width", ctypes.c_uint32),
        ("input_height", ctypes.c_uint32),
        ("num_joints", ctypes.c_uint32),
        ("focal_length", ctypes.c_float),
        ("scale_expand", ctypes.c_float),
        ("name", ctypes.c_char_p),
        ("precision", ctypes.c_char_p),
        ("target", ctypes.c_char_p),
    ]


@dataclass
class NV12Image:
    """NV12 (YUV 4:2:0 semi-planar) image passed directly to native preprocessing without Python RGB conversion.

    Either pass a single packed ``(H * 3 // 2, W)`` uint8 array in ``y`` (with ``uv=None``),
    or pass separate ``y`` ``(H, W)`` and ``uv`` ``(H // 2, W)`` / ``(H // 2, W // 2, 2)`` arrays.
    """

    y: np.ndarray
    uv: Optional[np.ndarray] = None
    width: int = 0
    height: int = 0
    y_stride: int = 0
    uv_stride: int = 0
    color_space: str = "bt601"


@dataclass
class ModelInfo:
    input_width: int
    input_height: int
    num_joints: int
    focal_length: float
    scale_expand: float
    name: str
    precision: str
    target: str


@dataclass
class Pose3DResult:
    bbox: np.ndarray            # (4,) [x1, y1, x2, y2]
    score: float
    global_orient: np.ndarray   # (1, 3, 3)
    body_pose: np.ndarray       # (23, 3, 3)
    betas: np.ndarray           # (10,)
    pred_cam: np.ndarray        # (3,)
    pred_cam_t: np.ndarray      # (3,)
    joints_3d: np.ndarray       # (24, 3) meters
    joints_2d: np.ndarray       # (24, 2) pixels


ImageInput = Union[np.ndarray, NV12Image, str, os.PathLike, Any]


def _preload_pandora_runtime() -> None:
    try:
        import pandora_runtime
        rt_dir = Path(pandora_runtime.__file__).resolve().parent
        for name in ("libpandora_runtime.so.5", "libpandora_runtime.so"):
            cand = rt_dir / name
            if cand.is_file():
                ctypes.CDLL(str(cand), mode=ctypes.RTLD_GLOBAL)
                return
    except Exception:
        pass


def _load_library(lib_path: Optional[str] = None) -> ctypes.CDLL:
    _preload_pandora_runtime()
    candidates = []
    if lib_path:
        candidates.append(Path(lib_path))
    env_p = os.environ.get("PANDORA_HMR2_LIB")
    if env_p:
        candidates.append(Path(env_p))
    here = Path(__file__).resolve()
    candidates.append(here.parent / "_lib" / "libpandora_hmr2_pose3d.so")
    candidates.append(here.parents[2] / "lib" / "libpandora_hmr2_pose3d.so")
    candidates.append(Path("sdk/lib/libpandora_hmr2_pose3d.so"))

    for c in candidates:
        if c.is_file():
            lib = ctypes.CDLL(str(c))
            break
    else:
        raise FileNotFoundError(f"libpandora_hmr2_pose3d.so not found in {[str(c) for c in candidates]}")

    lib.phmr2_version.restype = ctypes.c_char_p
    lib.phmr2_last_error.restype = ctypes.c_char_p
    lib.phmr2_last_inference_ms.restype = ctypes.c_double
    lib.phmr2_open.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
    lib.phmr2_open.restype = ctypes.c_int
    lib.phmr2_model_info.argtypes = [ctypes.c_void_p, ctypes.POINTER(_ModelInfo)]
    lib.phmr2_model_info.restype = ctypes.c_int
    lib.phmr2_estimate.argtypes = [ctypes.c_void_p, ctypes.POINTER(_Image), ctypes.POINTER(_BBox), ctypes.POINTER(_Pose3D)]
    lib.phmr2_estimate.restype = ctypes.c_int
    lib.phmr2_estimate_batch.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(_Image), ctypes.POINTER(_BBox), ctypes.c_size_t, ctypes.POINTER(_Pose3D)
    ]
    lib.phmr2_estimate_batch.restype = ctypes.c_int
    lib.phmr2_estimate_images_batch.argtypes = [
        ctypes.c_void_p, ctypes.POINTER(_Image), ctypes.POINTER(_BBox), ctypes.c_size_t, ctypes.POINTER(_Pose3D)
    ]
    lib.phmr2_estimate_images_batch.restype = ctypes.c_int
    lib.phmr2_close.argtypes = [ctypes.c_void_p]
    lib.phmr2_close.restype = None
    return lib


def _raise_c_error(rc: int, msg: str) -> None:
    text = msg or f"Native SDK call failed with error code {rc}"
    if rc == PHMR2_INVALID_ARGUMENT:
        raise ValueError(text)
    if rc == PHMR2_MODEL_ERROR:
        lower = text.lower()
        if "not found" in lower or "does not exist" in lower or "no such file" in lower:
            raise FileNotFoundError(text)
        raise RuntimeError(text)
    raise RuntimeError(text)


def _prepare_image(image: ImageInput, color: str) -> Tuple[_Image, int, int, Tuple[Any, ...]]:
    """Convert supported input types into a C _Image descriptor and keep backing buffers alive."""
    # 1. Zero-copy NV12Image -> native PHMR2_FORMAT_NV12
    if isinstance(image, NV12Image):
        if not isinstance(image.y, np.ndarray) or image.y.dtype != np.uint8:
            raise ValueError("NV12Image.y must be a uint8 numpy.ndarray")
        y_arr = np.ascontiguousarray(image.y)
        cs = image.color_space.lower()
        if cs == "bt601":
            c_color = COLOR_BT601
        elif cs == "bt709":
            c_color = COLOR_BT709
        else:
            raise ValueError(f"Unsupported NV12 color_space {image.color_space!r}; expected 'bt601' or 'bt709'")

        if image.uv is None:
            if image.width > 0 and image.height > 0:
                w, h = int(image.width), int(image.height)
                y_stride = int(image.y_stride) if image.y_stride > 0 else (y_arr.strides[0] if y_arr.ndim >= 2 else w)
            elif y_arr.ndim == 2 and y_arr.shape[0] % 3 == 0:
                h = (y_arr.shape[0] * 2) // 3
                w = y_arr.shape[1]
                y_stride = int(image.y_stride) if image.y_stride > 0 else y_arr.strides[0]
            else:
                raise ValueError(
                    "Packed NV12Image requires (H*3//2, W) uint8 array or explicit width and height"
                )
            if w <= 0 or h <= 0 or (w & 1) or (h & 1):
                raise ValueError(f"NV12Image requires positive even width and height, got {w}x{h}")
            uv_stride = int(image.uv_stride) if image.uv_stride > 0 else y_stride
            min_bytes = y_stride * h + uv_stride * (h // 2)
            if y_arr.nbytes < min_bytes:
                raise ValueError(f"Packed NV12 buffer too small: {y_arr.nbytes} < {min_bytes}")
            c_img = _Image(
                format=FORMAT_NV12,
                width=w,
                height=h,
                data=y_arr.ctypes.data,
                stride=y_stride,
                uv=0,
                uv_stride=uv_stride,
                color=c_color,
            )
            return c_img, w, h, (y_arr,)

        if not isinstance(image.uv, np.ndarray) or image.uv.dtype != np.uint8:
            raise ValueError("NV12Image.uv must be a uint8 numpy.ndarray")
        uv_arr = np.ascontiguousarray(image.uv)
        if y_arr.ndim != 2:
            raise ValueError(f"Separate-plane NV12Image.y must be 2D (H, W), got {y_arr.shape}")
        h = int(image.height) if image.height > 0 else y_arr.shape[0]
        w = int(image.width) if image.width > 0 else y_arr.shape[1]
        if w <= 0 or h <= 0 or (w & 1) or (h & 1):
            raise ValueError(f"NV12Image requires positive even width and height, got {w}x{h}")
        y_stride = int(image.y_stride) if image.y_stride > 0 else y_arr.strides[0]
        uv_stride = int(image.uv_stride) if image.uv_stride > 0 else (uv_arr.strides[0] if uv_arr.ndim >= 2 else w)
        if y_arr.nbytes < y_stride * h or uv_arr.nbytes < uv_stride * (h // 2):
            raise ValueError("NV12Image plane buffer is smaller than width/height/stride require")
        c_img = _Image(
            format=FORMAT_NV12,
            width=w,
            height=h,
            data=y_arr.ctypes.data,
            stride=y_stride,
            uv=uv_arr.ctypes.data,
            uv_stride=uv_stride,
            color=c_color,
        )
        return c_img, w, h, (y_arr, uv_arr)

    # 2. File path (str / os.PathLike)
    if isinstance(image, (str, os.PathLike)):
        path = Path(image)
        if not path.is_file():
            raise FileNotFoundError(f"Image file not found: {path}")
        try:
            from PIL import Image as PilImage

            with PilImage.open(path) as pil_img:
                arr = np.ascontiguousarray(pil_img.convert("RGB"), dtype=np.uint8)
            fmt = FORMAT_RGB
        except ImportError:
            import cv2

            arr = cv2.imread(str(path), cv2.IMREAD_COLOR)
            if arr is None:
                raise ValueError(f"Cannot decode image file: {path}")
            arr = np.ascontiguousarray(arr, dtype=np.uint8)
            fmt = FORMAT_BGR
        h, w = arr.shape[:2]
        c_img = _Image(format=fmt, width=w, height=h, data=arr.ctypes.data, stride=arr.strides[0], uv=0, uv_stride=0, color=0)
        return c_img, w, h, (arr,)

    # 3. PIL.Image.Image (duck-typed to avoid hard Pillow dependency)
    if hasattr(image, "convert") and hasattr(image, "size") and hasattr(image, "mode"):
        arr = np.ascontiguousarray(image.convert("RGB"), dtype=np.uint8)
        h, w = arr.shape[:2]
        c_img = _Image(format=FORMAT_RGB, width=w, height=h, data=arr.ctypes.data, stride=arr.strides[0], uv=0, uv_stride=0, color=0)
        return c_img, w, h, (arr,)

    # 4. NumPy BGR/RGB ndarray
    if color == "bgr":
        fmt = FORMAT_BGR
    elif color == "rgb":
        fmt = FORMAT_RGB
    else:
        raise ValueError(f"Unsupported color format {color!r}; expected 'bgr' or 'rgb'")

    if not isinstance(image, np.ndarray) or image.dtype != np.uint8:
        raise ValueError(
            f"Expected uint8 numpy.ndarray, NV12Image, PIL.Image, or file path, "
            f"got {type(image).__name__} ({getattr(image, 'dtype', None)})"
        )
    if image.ndim != 3 or image.shape[2] != 3:
        raise ValueError(f"Expected HxWx3 uint8 image, got {image.shape}")
    arr = np.ascontiguousarray(image)
    h, w = arr.shape[:2]
    c_img = _Image(format=fmt, width=w, height=h, data=arr.ctypes.data, stride=arr.strides[0], uv=0, uv_stride=0, color=0)
    return c_img, w, h, (arr,)


def version(lib_path: Optional[str] = None) -> str:
    lib = _load_library(lib_path)
    return lib.phmr2_version().decode("utf-8")


class HMR2Estimator:
    """High-level wrapper for Pandora HMR2.0 3D human pose and shape estimation on Qualcomm NPU."""

    def __init__(
        self,
        model_dir: str | os.PathLike,
        precision: str = "w8a16",
        *,
        runtime: Optional[Runtime] = None,
        lib_path: Optional[str] = None,
    ) -> None:
        model_path = Path(model_dir)
        if not model_path.exists():
            raise FileNotFoundError(f"Model directory not found: {model_path}")
        if runtime is not None and not isinstance(runtime, Runtime):
            raise TypeError(f"runtime must be a pandora_runtime.Runtime instance or None, got {type(runtime).__name__}")
        self._lib = _load_library(lib_path)
        self._runtime = runtime
        self._handle = ctypes.c_void_p()
        prec_bytes = precision.encode("utf-8") if precision else None
        if runtime is not None:
            with runtime.borrow_handle() as rt_handle:
                rc = self._lib.phmr2_open(str(model_path).encode("utf-8"), prec_bytes, rt_handle, ctypes.byref(self._handle))
        else:
            rc = self._lib.phmr2_open(str(model_path).encode("utf-8"), prec_bytes, None, ctypes.byref(self._handle))
        if rc != PHMR2_OK:
            msg = self._lib.phmr2_last_error().decode("utf-8", errors="replace")
            _raise_c_error(rc, msg)

    @classmethod
    def from_pretrained(
        cls,
        model_dir: str | os.PathLike,
        *,
        precision: str = "w8a16",
        runtime: Optional[Runtime] = None,
    ) -> "HMR2Estimator":
        """Load a local HMR2-Pose3D model directory containing ``models.json``."""
        return cls(model_dir, precision=precision, runtime=runtime)

    def _ensure_open(self) -> None:
        if not getattr(self, "_handle", None) or not self._handle.value:
            raise RuntimeError("HMR2Estimator is closed")

    @property
    def info(self) -> ModelInfo:
        self._ensure_open()
        ci = _ModelInfo()
        rc = self._lib.phmr2_model_info(self._handle, ctypes.byref(ci))
        if rc != PHMR2_OK:
            msg = self._lib.phmr2_last_error().decode("utf-8", errors="replace")
            _raise_c_error(rc, msg)
        return ModelInfo(
            input_width=ci.input_width,
            input_height=ci.input_height,
            num_joints=ci.num_joints,
            focal_length=ci.focal_length,
            scale_expand=ci.scale_expand,
            name=ci.name.decode("utf-8"),
            precision=ci.precision.decode("utf-8"),
            target=ci.target.decode("utf-8"),
        )

    @property
    def last_inference_ms(self) -> float:
        return float(self._lib.phmr2_last_inference_ms())

    @staticmethod
    def _wrap_pose(p: _Pose3D, bbox: Sequence[float], score: float = 1.0) -> Pose3DResult:
        return Pose3DResult(
            bbox=np.asarray(bbox, dtype=np.float32),
            score=float(score),
            global_orient=np.ctypeslib.as_array(p.global_orient).reshape(1, 3, 3).copy(),
            body_pose=np.ctypeslib.as_array(p.body_pose).reshape(23, 3, 3).copy(),
            betas=np.ctypeslib.as_array(p.betas).copy(),
            pred_cam=np.ctypeslib.as_array(p.pred_cam).copy(),
            pred_cam_t=np.ctypeslib.as_array(p.pred_cam_t).copy(),
            joints_3d=np.ctypeslib.as_array(p.joints_3d).reshape(24, 3).copy(),
            joints_2d=np.ctypeslib.as_array(p.joints_2d).reshape(24, 2).copy(),
        )

    def estimate(
        self,
        image: ImageInput,
        bboxes: Optional[Sequence[Sequence[float]]] = None,
        scores: Optional[Sequence[float]] = None,
        color: str = "bgr",
    ) -> List[Pose3DResult]:
        self._ensure_open()
        c_img, w, h, _keepalive = _prepare_image(image, color)

        if bboxes is None:
            out = _Pose3D()
            rc = self._lib.phmr2_estimate(self._handle, ctypes.byref(c_img), None, ctypes.byref(out))
            if rc != PHMR2_OK:
                msg = self._lib.phmr2_last_error().decode("utf-8", errors="replace")
                _raise_c_error(rc, msg)
            return [self._wrap_pose(out, [0.0, 0.0, float(w), float(h)], 1.0)]

        n = len(bboxes)
        if scores is not None and len(scores) != n:
            raise ValueError(f"scores length ({len(scores)}) must match bboxes length ({n})")
        if n == 0:
            return []
        box_arr = np.asarray(bboxes, dtype=np.float32)
        if box_arr.ndim != 2 or box_arr.shape[1] != 4 or not np.isfinite(box_arr).all():
            raise ValueError(f"Expected bboxes of shape (N, 4) with finite coordinates, got {box_arr.shape}")
        c_boxes = (_BBox * n)(*[_BBox(float(b[0]), float(b[1]), float(b[2]), float(b[3])) for b in box_arr])
        c_outs = (_Pose3D * n)()
        rc = self._lib.phmr2_estimate_batch(self._handle, ctypes.byref(c_img), c_boxes, n, c_outs)
        if rc != PHMR2_OK:
            msg = self._lib.phmr2_last_error().decode("utf-8", errors="replace")
            _raise_c_error(rc, msg)
        return [
            self._wrap_pose(c_outs[i], bboxes[i], scores[i] if scores is not None else 1.0)
            for i in range(n)
        ]

    def estimate_batch(
        self,
        image: ImageInput,
        bboxes: Sequence[Sequence[float]],
        scores: Optional[Sequence[float]] = None,
        color: str = "bgr",
    ) -> List[Pose3DResult]:
        """Estimate 3D poses for multiple person bounding boxes in one image via QNN Batch Multiplier."""
        return self.estimate(image, bboxes=bboxes, scores=scores, color=color)

    def estimate_images_batch(
        self,
        images: Sequence[ImageInput],
        bboxes: Optional[Sequence[Optional[Sequence[float]]]] = None,
        scores: Optional[Sequence[float]] = None,
        color: str = "bgr",
    ) -> List[Pose3DResult]:
        """Estimate 3D poses for multiple independent images (each with optional bbox) via QNN Batch Multiplier."""
        self._ensure_open()
        n = len(images)
        if bboxes is not None and len(bboxes) != n:
            raise ValueError(f"bboxes length ({len(bboxes)}) must match images length ({n})")
        if scores is not None and len(scores) != n:
            raise ValueError(f"scores length ({len(scores)}) must match images length ({n})")
        if n == 0:
            return []

        c_imgs = (_Image * n)()
        dims: List[Tuple[int, int]] = []
        keepalives: List[Tuple[Any, ...]] = []
        for i, img in enumerate(images):
            c_img, w, h, ka = _prepare_image(img, color)
            c_imgs[i] = c_img
            dims.append((w, h))
            keepalives.append(ka)

        if bboxes is None:
            c_boxes_arg = None
            out_bboxes = [[0.0, 0.0, float(w), float(h)] for (w, h) in dims]
        else:
            c_boxes = (_BBox * n)()
            out_bboxes = []
            for i, b in enumerate(bboxes):
                if b is None:
                    w, h = dims[i]
                    box_vals = [0.0, 0.0, float(w), float(h)]
                else:
                    arr = np.asarray(b, dtype=np.float32)
                    if arr.shape != (4,) or not np.isfinite(arr).all():
                        raise ValueError(f"Expected bbox of shape (4,) with finite coordinates at index {i}, got {arr.shape}")
                    box_vals = [float(arr[0]), float(arr[1]), float(arr[2]), float(arr[3])]
                c_boxes[i] = _BBox(box_vals[0], box_vals[1], box_vals[2], box_vals[3])
                out_bboxes.append(box_vals)
            c_boxes_arg = c_boxes

        c_outs = (_Pose3D * n)()
        rc = self._lib.phmr2_estimate_images_batch(self._handle, c_imgs, c_boxes_arg, n, c_outs)
        if rc != PHMR2_OK:
            msg = self._lib.phmr2_last_error().decode("utf-8", errors="replace")
            _raise_c_error(rc, msg)
        return [
            self._wrap_pose(c_outs[i], out_bboxes[i], scores[i] if scores is not None else 1.0)
            for i in range(n)
        ]

    def close(self) -> None:
        if getattr(self, "_handle", None) and self._handle.value:
            self._lib.phmr2_close(self._handle)
            self._handle = ctypes.c_void_p()

    def __enter__(self) -> "HMR2Estimator":
        return self

    def __exit__(self, *args) -> None:
        self.close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass


def draw_pose_2d(image_bgr: np.ndarray, results: Sequence[Pose3DResult]) -> np.ndarray:
    """Draw projected 24-joint SMPL skeleton and bounding boxes on a BGR image."""
    import cv2

    vis = image_bgr.copy()
    for r in results:
        x1, y1, x2, y2 = [int(round(v)) for v in r.bbox]
        cv2.rectangle(vis, (x1, y1), (x2, y2), (0, 220, 120), 2)
        pts = r.joints_2d
        for a, b in SMPL_24_SKELETON_EDGES:
            pa = (int(round(pts[a, 0])), int(round(pts[a, 1])))
            pb = (int(round(pts[b, 0])), int(round(pts[b, 1])))
            cv2.line(vis, pa, pb, (0, 200, 255), 2, cv2.LINE_AA)
        for j in range(24):
            pj = (int(round(pts[j, 0])), int(round(pts[j, 1])))
            cv2.circle(vis, pj, 3, (40, 80, 255), -1, cv2.LINE_AA)
    return vis

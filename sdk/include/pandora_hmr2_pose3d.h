#ifndef PANDORA_HMR2_POSE3D_H
#define PANDORA_HMR2_POSE3D_H

#include <stddef.h>
#include <stdint.h>

#include "pandora_runtime.h"

#ifdef __cplusplus
extern "C" {
#endif

#define PHMR2_API __attribute__((visibility("default")))
#define PHMR2_VERSION "1.0.0"

#define PHMR2_NUM_JOINTS 24u
#define PHMR2_NUM_BODY_JOINTS 23u
#define PHMR2_NUM_BETAS 10u
#define PHMR2_MAX_BATCH 32u

typedef struct phmr2_model phmr2_model_t;

enum {
    PHMR2_OK = 0,
    PHMR2_INVALID_ARGUMENT = -1,
    PHMR2_MODEL_ERROR = -2,
    PHMR2_BACKEND_ERROR = -3,
    PHMR2_STATE_ERROR = -4,
    PHMR2_INTERNAL_ERROR = -5
};

typedef enum {
    PHMR2_FORMAT_RGB = 0,
    PHMR2_FORMAT_BGR = 1,
    PHMR2_FORMAT_NV12 = 2
} phmr2_format_t;

typedef enum {
    PHMR2_COLOR_BT601 = 0,
    PHMR2_COLOR_BT709 = 1
} phmr2_color_t;

typedef struct {
    phmr2_format_t format;
    uint32_t width;
    uint32_t height;
    const uint8_t *data;
    uint32_t stride;
    const uint8_t *uv;
    uint32_t uv_stride;
    phmr2_color_t color;
} phmr2_image_t;

typedef struct {
    float x1;
    float y1;
    float x2;
    float y2;
} phmr2_bbox_t;

/* Output 3D human pose, body shape, and camera parameters for one person. */
typedef struct {
    float global_orient[9];         /* (1, 3, 3) root rotation matrix, row-major */
    float body_pose[23 * 9];        /* (23, 3, 3) body joint rotation matrices, row-major */
    float betas[10];                /* (10,) SMPL body shape parameters */
    float pred_cam[3];              /* (3,) weak-perspective camera [scale, tx, ty] */
    float pred_cam_t[3];            /* (3,) 3D camera translation */
    float joints_3d[24 * 3];        /* (24, 3) SMPL 3D joints in meters */
    float joints_2d[24 * 2];        /* (24, 2) projected 2D joints in source-image pixels */
} phmr2_pose3d_t;

typedef struct {
    uint32_t input_width;
    uint32_t input_height;
    uint32_t num_joints;
    float focal_length;
    float scale_expand;
    const char *name;
    const char *precision;
    const char *target;
} phmr2_model_info_t;

PHMR2_API const char *phmr2_version(void);
PHMR2_API const char *phmr2_last_error(void);
PHMR2_API double phmr2_last_inference_ms(void);

PHMR2_API int phmr2_open(const char *model_dir, const char *precision,
                         const pandora_runtime_t *runtime, phmr2_model_t **out);
PHMR2_API int phmr2_model_info(const phmr2_model_t *model, phmr2_model_info_t *info);
PHMR2_API const char *phmr2_joint_name(uint32_t index);

/* Estimate 3D pose for one person. If bbox is NULL, uses a centered 4:3 crop of the frame. */
PHMR2_API int phmr2_estimate(phmr2_model_t *model, const phmr2_image_t *image,
                             const phmr2_bbox_t *bbox, phmr2_pose3d_t *out_pose);

/* Estimate 3D poses for count persons in one frame using QNN Batch Multiplier. */
PHMR2_API int phmr2_estimate_batch(phmr2_model_t *model, const phmr2_image_t *image,
                                   const phmr2_bbox_t *bboxes, size_t count,
                                   phmr2_pose3d_t *out_poses);

/* Estimate 3D poses for count independent images (each with optional bbox) using QNN Batch Multiplier.
 * If bboxes is NULL, each image uses a centered 4:3 crop of that frame. */
PHMR2_API int phmr2_estimate_images_batch(phmr2_model_t *model,
                                          const phmr2_image_t *images,
                                          const phmr2_bbox_t *bboxes,
                                          size_t count,
                                          phmr2_pose3d_t *out_poses);

/* Estimate 3D pose from a pre-cropped RGB24 image (width x height == model input size). */
PHMR2_API int phmr2_estimate_cropped(phmr2_model_t *model, const uint8_t *rgb_data,
                                     uint32_t width, uint32_t height,
                                     float crop_cx, float crop_cy,
                                     float crop_box_w, float crop_box_h,
                                     phmr2_pose3d_t *out_pose);

/* Estimate 3D poses from count pre-cropped RGB24 images using QNN Batch Multiplier. */
PHMR2_API int phmr2_estimate_cropped_batch(phmr2_model_t *model,
                                           const uint8_t *const *rgb_crops,
                                           uint32_t width, uint32_t height,
                                           const float *crop_cx,
                                           const float *crop_cy,
                                           const float *crop_box_w,
                                           const float *crop_box_h,
                                           size_t count,
                                           phmr2_pose3d_t *out_poses);

PHMR2_API void phmr2_close(phmr2_model_t *model);

#ifdef __cplusplus
}
#endif

#endif /* PANDORA_HMR2_POSE3D_H */

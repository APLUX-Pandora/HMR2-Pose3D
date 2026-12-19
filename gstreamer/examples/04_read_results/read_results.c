/* Read GstPandoraPose3DMeta produced by the v2 three-element HMR2 chain in C. */
#include <gst/gst.h>
#include <gst/video/video.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "pandora_hmr2_pose3d.h"

#define GST_PANDORA_POSE3D_MAX_PERSONS 16

typedef struct {
    phmr2_bbox_t bbox;
    float score;
    phmr2_pose3d_t pose;
} GstPandoraPose3DPerson;

typedef struct {
    GstMeta meta;
    guint num_persons;
    GstPandoraPose3DPerson persons[GST_PANDORA_POSE3D_MAX_PERSONS];
} GstPandoraPose3DMeta;

typedef struct {
    GMainLoop *loop;
    int frames;
    int max_frames;
    int had_error;
} AppCtx;

static GstPadProbeReturn on_buffer(GstPad *pad, GstPadProbeInfo *info, gpointer user_data) {
    (void)pad;
    AppCtx *ctx = (AppCtx *)user_data;
    GstBuffer *buf = GST_PAD_PROBE_INFO_BUFFER(info);
    if (!buf) return GST_PAD_PROBE_OK;

    ctx->frames++;
    GType api = g_type_from_name("GstPandoraPose3DMetaAPI");
    GstPandoraPose3DMeta *m = api ? (GstPandoraPose3DMeta *)gst_buffer_get_meta(buf, api) : NULL;
    if (m && m->num_persons > 0) {
        const GstPandoraPose3DPerson *p = &m->persons[0];
        printf("frame=%03d persons=%u bbox=[%.1f,%.1f,%.1f,%.1f] pelvis_3d=(%.3f,%.3f,%.3f)\n",
               ctx->frames, m->num_persons,
               p->bbox.x1, p->bbox.y1, p->bbox.x2, p->bbox.y2,
               p->pose.joints_3d[0], p->pose.joints_3d[1], p->pose.joints_3d[2]);
    } else {
        printf("frame=%03d persons=0\n", ctx->frames);
    }

    if (ctx->frames >= ctx->max_frames) {
        g_main_loop_quit(ctx->loop);
    }
    return GST_PAD_PROBE_OK;
}

static gboolean on_bus_msg(GstBus *bus, GstMessage *msg, gpointer user_data) {
    (void)bus;
    AppCtx *ctx = (AppCtx *)user_data;
    if (GST_MESSAGE_TYPE(msg) == GST_MESSAGE_EOS) {
        g_main_loop_quit(ctx->loop);
    } else if (GST_MESSAGE_TYPE(msg) == GST_MESSAGE_ERROR) {
        GError *err = NULL;
        gchar *dbg = NULL;
        gst_message_parse_error(msg, &err, &dbg);
        fprintf(stderr, "ERROR: %s (%s)\n", err ? err->message : "unknown", dbg ? dbg : "");
        g_clear_error(&err);
        g_free(dbg);
        ctx->had_error = 1;
        g_main_loop_quit(ctx->loop);
    }
    return TRUE;
}

int main(int argc, char **argv) {
    gst_init(&argc, &argv);
    const char *video = argc > 1 ? argv[1] : "samples/videos/solo_dance.mp4";
    const char *model = argc > 2 ? argv[2] : "models";
    const char *dec = getenv("H264_DEC");
    const char *nv12_caps = getenv("NV12_CAPS");
    if (!nv12_caps || !*nv12_caps) {
        nv12_caps = getenv("HW_CAPS");
    }
    char profile_dec[128] = {0};
    char profile_caps[256] = {0};
    if (!dec || !*dec || !nv12_caps || !*nv12_caps) {
        const char *candidates[] = {
            "gstreamer/basics/profile.sh",
            "basics/profile.sh",
            "../../basics/profile.sh",
            NULL
        };
        const char *profile_path = NULL;
        for (int i = 0; candidates[i]; ++i) {
            if (g_file_test(candidates[i], G_FILE_TEST_IS_REGULAR)) {
                profile_path = candidates[i];
                break;
            }
        }
        if (!profile_path) {
            fprintf(stderr, "ERROR: Cannot find gstreamer/basics/profile.sh; set H264_DEC and HW_CAPS or run from Demo root\n");
            return 1;
        }
        gchar *cmd = g_strdup_printf(
            "bash -lc '. \"%s\" && printf \"%%s\\n%%s\\n\" \"$H264_DEC\" \"$HW_CAPS\"'",
            profile_path);
        gchar *out = NULL;
        gint exit_status = 0;
        GError *spawn_err = NULL;
        gboolean ok = g_spawn_command_line_sync(cmd, &out, NULL, &exit_status, &spawn_err);
        g_free(cmd);
        if (!ok || exit_status != 0 || !out) {
            fprintf(stderr, "ERROR: Failed to invoke basics/profile.sh: %s\n",
                    spawn_err ? spawn_err->message : "non-zero exit");
            g_clear_error(&spawn_err);
            g_free(out);
            return 1;
        }
        gchar **lines = g_strsplit(out, "\n", 3);
        g_free(out);
        if (lines && lines[0]) {
            g_strlcpy(profile_dec, g_strstrip(lines[0]), sizeof(profile_dec));
        }
        if (lines && lines[0] && lines[1]) {
            g_strlcpy(profile_caps, g_strstrip(lines[1]), sizeof(profile_caps));
        }
        g_strfreev(lines);
        if (!dec || !*dec) {
            dec = profile_dec;
        }
        if (!nv12_caps || !*nv12_caps) {
            nv12_caps = profile_caps;
        }
    }
    if (!dec || !*dec || !nv12_caps || !*nv12_caps) {
        fprintf(stderr, "ERROR: Failed to resolve H264_DEC and HW_CAPS from basics/profile.sh\n");
        return 1;
    }

    gchar *desc = g_strdup_printf(
        "filesrc location=\"%s\" ! qtdemux ! h264parse ! %s ! %s ! "
        "queue ! pandorahmrpreproc max-persons=4 ! "
        "queue ! pandorahmrinfer model=\"%s\" precision=w8a16 ! "
        "queue ! pandorahmrpost name=post max-detections=4 ! fakesink sync=false",
        video, dec, nv12_caps, model);

    GError *err = NULL;
    GstElement *pipeline = gst_parse_launch(desc, &err);
    g_free(desc);
    if (!pipeline) {
        fprintf(stderr, "Failed to create pipeline: %s\n", err ? err->message : "unknown");
        g_clear_error(&err);
        return 1;
    }

    AppCtx ctx = { g_main_loop_new(NULL, FALSE), 0, 10, 0 };
    GstElement *post = gst_bin_get_by_name(GST_BIN(pipeline), "post");
    GstPad *src_pad = gst_element_get_static_pad(post, "src_0");
    if (src_pad) {
        gst_pad_add_probe(src_pad, GST_PAD_PROBE_TYPE_BUFFER, on_buffer, &ctx, NULL);
        gst_object_unref(src_pad);
    }
    gst_object_unref(post);

    GstBus *bus = gst_element_get_bus(pipeline);
    gst_bus_add_watch(bus, on_bus_msg, &ctx);
    gst_object_unref(bus);

    GstStateChangeReturn sret = gst_element_set_state(pipeline, GST_STATE_PLAYING);
    if (sret == GST_STATE_CHANGE_FAILURE) {
        fprintf(stderr, "ERROR: Failed to transition pipeline to PLAYING\n");
        ctx.had_error = 1;
    } else {
        g_main_loop_run(ctx.loop);
    }
    gst_element_set_state(pipeline, GST_STATE_NULL);

    gst_object_unref(pipeline);
    g_main_loop_unref(ctx.loop);
    printf("Processed %d frame(s)\n", ctx.frames);
    return ctx.had_error ? 1 : 0;
}

#!/bin/bash
# Source from the Demo root before running gst-inspect-1.0 or gstreamer/examples/*.sh:
#   source gstreamer/setup_env.sh

_gst_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
_demo_root="$(cd "$_gst_dir/.." && pwd)"

export GST_PLUGIN_PATH="${_gst_dir}/plugins${GST_PLUGIN_PATH:+:${GST_PLUGIN_PATH}}"
export LD_LIBRARY_PATH="${_demo_root}/sdk/lib${LD_LIBRARY_PATH:+:${LD_LIBRARY_PATH}}"

_rt_dir=""
for _py in "${_demo_root}/.venv/bin/python" python3; do
  if command -v "$_py" >/dev/null 2>&1; then
    _rt_dir="$("$_py" -c 'import pathlib, pandora_runtime; print(pathlib.Path(pandora_runtime.__file__).resolve().parent)' 2>/dev/null || true)"
    [ -n "$_rt_dir" ] && break
  fi
done
if [ -n "$_rt_dir" ]; then
  export LD_LIBRARY_PATH="${_rt_dir}:${LD_LIBRARY_PATH}"
fi
unset _gst_dir _demo_root _rt_dir _py

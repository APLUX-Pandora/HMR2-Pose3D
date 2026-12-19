#!/bin/bash
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
DEMO_ROOT="$(cd "$DIR/../../.." && pwd)"
cc -std=c11 -Wall -Wextra \
  -I "$DEMO_ROOT/sdk/include" \
  "$DIR/read_results.c" \
  $(pkg-config --cflags --libs gstreamer-1.0) \
  -o "$DIR/read_results"
echo "Built $DIR/read_results"

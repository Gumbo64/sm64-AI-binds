#!/usr/bin/env bash
# Build the headless vis_ares VI scorer against a scratch copy of ares (never committed).
#   ARES_SRC   read-only pristine ares clone      (default runs/ares_vi/ares)
#   ARES_WORK  writable scratch dir (src+build)   (default ~/.cache/venturi_vis_ares)
#   OUT        installed binary                    (default $ARES_WORK/vis_ares)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENTURI="$(cd "$HERE/../.." && pwd)"
ARES_SRC="${ARES_SRC:-$VENTURI/runs/ares_vi/ares}"
ARES_WORK="${ARES_WORK:-${XDG_CACHE_HOME:-$HOME/.cache}/venturi_vis_ares}"
OUT="${OUT:-$ARES_WORK/vis_ares}"
JOBS="${JOBS:-$(nproc)}"
mkdir -p "$ARES_WORK"
if [ ! -f "$ARES_WORK/src/CMakeLists.txt" ]; then
  cp -a "$ARES_SRC" "$ARES_WORK/src" && chmod -R u+w "$ARES_WORK/src"
fi
python3 "$HERE/apply_hooks.py" "$ARES_WORK/src"
if ! grep -q "VIS_ARES_SRC" "$ARES_WORK/src/CMakeLists.txt"; then
  # insert before message_configuration() (top-level CMakeLists ends in return())
  python3 - "$ARES_WORK/src/CMakeLists.txt" "$HERE" <<'PY'
import sys
p, here = sys.argv[1], sys.argv[2]
t = open(p).read()
blk = f'set(VIS_ARES_SRC "{here}/vis_ares.cpp")\nadd_subdirectory("{here}" vis_ares_bin)\n\n'
open(p, "w").write(t.replace("message_configuration()", blk + "message_configuration()", 1))
PY
fi
cmake -S "$ARES_WORK/src" -B "$ARES_WORK/build" -DARES_CORES=n64 -DCMAKE_BUILD_TYPE=Release -DARES_SKIP_DEPS=ON -Wno-dev >/dev/null
cmake --build "$ARES_WORK/build" --target vis_ares -j "$JOBS"
BIN="$(find "$ARES_WORK/build/" -type f -name vis_ares -perm -u+x | head -1)"
[ -n "$BIN" ] || { echo "vis_ares binary not found" >&2; exit 1; }
[ "$BIN" = "$OUT" ] || cp "$BIN" "$OUT"
echo "$OUT"

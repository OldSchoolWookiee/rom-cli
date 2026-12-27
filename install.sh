#!/usr/bin/env bash
# Builds a self-contained, repo-local CLI installation.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
SRC="$ROOT/bin"
BUILD_DIR="${BUILD_DIR:-$ROOT/build}"
DEST="$BUILD_DIR/bin"
VENV="$BUILD_DIR/venv"
PY="${PYTHON:-python3}"

command -v "$PY" >/dev/null || { echo "python3 not found"; exit 1; }
mkdir -p "$DEST" "$(dirname "$VENV")"

if [ ! -x "$VENV/bin/python" ]; then
  echo "creating venv in ${VENV}"
  "$PY" -m venv "$VENV"
fi

echo "installing textual"
"$VENV/bin/pip" install -q --upgrade pip >/dev/null 2>&1 || true
"$VENV/bin/pip" install -q textual

write_wrapper() {
  local name="$1" target="$2"
  cat > "$DEST/$name" <<EOF
#!/bin/sh
exec "$VENV/bin/python" "$target" "\$@"
EOF
  chmod 755 "$DEST/$name"
}

write_wrapper rom "$SRC/rom"
write_wrapper rom-gui "$SRC/rom-gui"

if [ -f "$SRC/rom-remote" ]; then
  install -m 755 "$SRC/rom-remote" "$DEST/rom-remote"
fi

echo "built: $DEST/rom (venv: $VENV)"
echo "run: $DEST/rom -l    |    $DEST/rom --index"

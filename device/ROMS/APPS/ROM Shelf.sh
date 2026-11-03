#!/bin/sh
HERE=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
ROM_ROOT=$(CDPATH= cd -- "$HERE/.." && pwd)
APP="$HERE/rom-shelf"
export ROM_DIR="$ROM_ROOT"
export PYSDL2_DLL_PATH="/usr/lib"
cd "$APP" || exit 1
exec python3 "$APP/rom-native.py" > "$APP/log.txt" 2>&1

#!/bin/sh
HERE=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
ROM_ROOT=$(CDPATH= cd -- "$HERE/.." && pwd)
APP="$HERE/rom-shelf"
export ROM_DIR="$ROM_ROOT"
export PYSDL2_DLL_PATH="/usr/lib"
export PYTHONUNBUFFERED=1
cd "$APP" || exit 1
printf '\n--- ROM Shelf launch %s ---\n' "$(date)" >> "$APP/log.txt"
exec python3 -u "$APP/rom-native.py" >> "$APP/log.txt" 2>&1

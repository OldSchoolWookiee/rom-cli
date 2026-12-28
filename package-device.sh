#!/bin/sh
# Package the app in the Stock OS Roms/APPS layout on a mounted SD card.
set -eu

if [ "$#" -ne 1 ]; then
  echo "usage: $0 /path/to/SD-card/Roms" >&2
  exit 2
fi

ROMS=$(CDPATH= cd -- "$1" && pwd)
APPS="$ROMS/APPS"
APP="$APPS/rom-shelf"
mkdir -p "$APP" "$APPS/Imgs"
cp "$(dirname "$0")/bin/rom" "$APP/rom"
cp "$(dirname "$0")/bin/rom-native.py" "$APP/rom-native.py"
cp "$(dirname "$0")/bin/native_catalog.py" "$(dirname "$0")/bin/native-games.json" "$APP/"
cp "$(dirname "$0")/assets/sdl2-stock.zip" "$APP/sdl2.zip"
cp "$(dirname "$0")/assets/rom-shelf-icon.png" "$APPS/Imgs/ROM Shelf.png"
chmod 755 "$APP/rom" "$APP/rom-native.py"
cat > "$APPS/ROM Shelf.sh" <<'EOF'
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
EOF
chmod 755 "$APPS/ROM Shelf.sh"
echo "Packaged ROM Shelf in $APPS"

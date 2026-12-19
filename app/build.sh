#!/usr/bin/env bash
# Builds Infinite.app (menu bar app + native UI) around the Python agent backend.
#   ./build.sh            release build into app/build/Infinite.app
#   ./build.sh --install  move into ~/Applications and preserve the previous version
#   INFINITE_BIN=/path/to/infinite ./build.sh   use an external backend instead
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd .. && pwd)"
VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$ROOT/src/infinite/__init__.py")"
BUILD="$(git -C "$ROOT" rev-list --count HEAD 2>/dev/null || echo 1)"
BACKEND="${INFINITE_BIN:-}"
APP="${INFINITE_BUILD_DIR:-build}/Infinite.app"

if [[ -e "$APP" && "$APP" -ef "$HOME/Applications/Infinite.app" ]]; then
  echo "Use a staging directory and --install to preserve your installed app." >&2
  exit 1
fi

swift build -c release
BIN="$(swift build -c release --show-bin-path)/Infinite"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$BIN" "$APP/Contents/MacOS/Infinite"
sed -e "s|__VERSION__|$VERSION|" -e "s|__BUILD__|$BUILD|" -e "s|__BACKEND__|$BACKEND|" Resources/Info.plist > "$APP/Contents/Info.plist"

ICON=build/AppIcon.icns
if [[ ! -f $ICON || scripts/make-icon.swift -nt $ICON ]]; then
  SET=build/AppIcon.iconset
  rm -rf "$SET" && mkdir -p "$SET"
  swift scripts/make-icon.swift build/icon-1024.png
  for s in 16 32 128 256 512; do
    sips -z $s $s build/icon-1024.png --out "$SET/icon_${s}x${s}.png" >/dev/null
    sips -z $((s * 2)) $((s * 2)) build/icon-1024.png --out "$SET/icon_${s}x${s}@2x.png" >/dev/null
  done
  iconutil -c icns "$SET" -o "$ICON"
fi
cp "$ICON" "$APP/Contents/Resources/AppIcon.icns"

if [[ -z "$BACKEND" ]]; then
  "$ROOT/.venv/bin/python" scripts/package-runtime.py "$APP/Contents/Resources/runtime"
  BACKEND="bundled"
fi

codesign --force --sign - --identifier dev.infinite.app "$APP" >/dev/null
echo "built $APP ($VERSION, backend: ${BACKEND/#$HOME/~})"

if [[ "${1:-}" == "--install" ]]; then
  bash scripts/install.sh "$APP"
fi

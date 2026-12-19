#!/usr/bin/env bash
# Builds Infinite.app (menu bar app + native UI) around the Python agent backend.
#   ./build.sh            optimized development build into app/build/Infinite.app
#   ./build.sh --install  replace the installed development build in ~/Applications
#   INFINITE_BIN=/path/to/infinite ./build.sh   use an external backend instead
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd .. && pwd)"
VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$ROOT/src/infinite/__init__.py")"
BUILD="$(git -C "$ROOT" rev-list --count HEAD 2>/dev/null || echo 1)"
BACKEND="${INFINITE_BIN:-}"
OUTPUT="${INFINITE_BUILD_DIR:-build}/Infinite.app"

swift build -c release
BIN="$(swift build -c release --show-bin-path)/Infinite"

STAGE="$(mktemp -d .build/package.XXXXXX)"
trap 'rm -rf "$STAGE"' EXIT
APP="$STAGE/Infinite.app"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$BIN" "$APP/Contents/MacOS/Infinite"
sed -e "s|__VERSION__|$VERSION|" -e "s|__BUILD__|$BUILD|" -e "s|__BACKEND__|$BACKEND|" Resources/Info.plist > "$APP/Contents/Info.plist"

ICON=.build/AppIcon.icns
if [[ ! -f $ICON || scripts/make-icon.swift -nt $ICON ]]; then
  SET="$STAGE/AppIcon.iconset"
  mkdir -p "$SET"
  swift scripts/make-icon.swift "$STAGE/icon-1024.png"
  for s in 16 32 128 256 512; do
    sips -z $s $s "$STAGE/icon-1024.png" --out "$SET/icon_${s}x${s}.png" >/dev/null
    sips -z $((s * 2)) $((s * 2)) "$STAGE/icon-1024.png" --out "$SET/icon_${s}x${s}@2x.png" >/dev/null
  done
  iconutil -c icns "$SET" -o "$STAGE/AppIcon.icns"
  mv "$STAGE/AppIcon.icns" "$ICON"
fi
cp "$ICON" "$APP/Contents/Resources/AppIcon.icns"

if [[ -z "$BACKEND" ]]; then
  "$ROOT/.venv/bin/python" scripts/package-runtime.py "$APP/Contents/Resources/runtime"
  BACKEND="bundled"
fi

codesign --force --sign - --identifier dev.infinite.app "$APP" >/dev/null
if [[ "${1:-}" == "--install" ]]; then
  bash scripts/install.sh "$APP"
else
  /usr/bin/python3 scripts/publish.py "$APP" "$OUTPUT"
  echo "built $OUTPUT ($VERSION, backend: ${BACKEND/#$HOME/~})"
fi

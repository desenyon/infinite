#!/bin/bash
# Move the verified bundle intact. Keep the existing app and its exact signature.
set -euo pipefail
source_app="$1"
destination="$HOME/Applications/Infinite.app"
previous="$HOME/Library/Application Support/Infinite/Previous Builds"
codesign --verify --strict --deep "$source_app"
mkdir -p "$HOME/Applications" "$previous"
if [[ -e "$destination" ]]; then
  if [[ "$source_app" -ef "$destination" ]]; then exit 0; fi
  if ps -axo comm= | grep -Fx "$destination/Contents/MacOS/Infinite" >/dev/null; then
    echo "Quit the running Infinite before updating." >&2
    exit 1
  fi
  backup="$(mktemp -d "$previous/$(date +%Y%m%d-%H%M%S).XXXXXX")"
  mv "$destination" "$backup/Infinite.app"
  echo "Preserved $backup/Infinite.app"
fi
if ! mv "$source_app" "$destination"; then
  if [[ -n "${backup:-}" && ! -e "$destination" ]]; then
    mv "$backup/Infinite.app" "$destination"
  fi
  exit 1
fi
codesign --verify --strict --deep "$destination"
echo "Installed $destination"

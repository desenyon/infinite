#!/bin/bash
set -euo pipefail
exec /usr/bin/python3 "$(dirname "$0")/publish.py" "$1" --install

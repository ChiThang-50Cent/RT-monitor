#!/bin/bash
# Usage: lock.sh [--refresh]
# Downloads the packages pinned in packages.lock and pins additions from packages.txt.
# --refresh replaces every pin with the version currently on the Alpine mirror.
set -euo pipefail

HERE=$(dirname "$(realpath "$0")")
exec python3 "$HERE/package_payload.py" extend "$@"

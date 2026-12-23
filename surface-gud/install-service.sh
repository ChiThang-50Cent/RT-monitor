#!/bin/sh
# Usage: install-service.sh
# Installs and starts the display sender as a user service that runs from this checkout.
set -eu
here=$(dirname "$(realpath "$0")")
unit=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/surface-display.service
mkdir -p "$(dirname "$unit")"
sed "s|@REPO@|$(dirname "$here")|" "$here/surface-display.service" > "$unit"
systemctl --user daemon-reload
systemctl --user enable surface-display.service
systemctl --user restart surface-display.service

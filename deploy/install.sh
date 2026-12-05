#!/usr/bin/env bash
# Install ipixel-bridge into its own virtual environment and run it under systemd.
#
#   sudo ./deploy/install.sh            # installs in the directory this repository is in
#
# It needs python3 with the venv module, BlueZ and systemd. Nothing is installed system-wide:
# the Python packages go into .venv, and the unit file stays here and is linked into systemd.
set -euo pipefail

DIR="$(cd "$(dirname "$0")/.." && pwd)"
PYTHON="${PYTHON:-python3}"
cd "$DIR"

echo "Creating the virtual environment in $DIR/.venv"
"$PYTHON" -m venv .venv
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet .

if [ ! -f config.toml ]; then
    cp config.example.toml config.toml
    echo "Wrote $DIR/config.toml: set panel.address (run '.venv/bin/ipixel-bridge scan' to find it)"
fi

sed "s#@DIR@#$DIR#g" deploy/ipixel-bridge.service > ipixel-bridge.service
systemctl link "$DIR/ipixel-bridge.service"
systemctl daemon-reload
systemctl enable ipixel-bridge.service
systemctl restart ipixel-bridge.service
sleep 2
systemctl --no-pager --lines=5 status ipixel-bridge.service || true
echo
echo "Logs: journalctl -u ipixel-bridge -f"
echo "Web page: http://$(hostname -I 2>/dev/null | awk '{print $1}'):$(grep -E '^\s*port\s*=' config.toml | head -1 | tr -dc '0-9' || echo 9616)/"

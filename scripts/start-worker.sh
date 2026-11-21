#!/usr/bin/env bash
set -euo pipefail
if [[ -f "$HOME/.config/mgv/intern.env" ]]; then
  source "$HOME/.config/mgv/intern.env"
fi
cd /mnt/d/wyb/mgv
exec "$HOME/.local/share/mgv/venv/bin/python" run.py --data-dir "$HOME/.local/share/mgv/data" "$@"

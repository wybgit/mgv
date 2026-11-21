#!/usr/bin/env bash
set -euo pipefail
source "$HOME/.nvm/nvm.sh"
nvm use 24 >/dev/null
if [[ -f "$HOME/.config/mgv/intern.env" ]]; then
  source "$HOME/.config/mgv/intern.env"
fi
cd /mnt/d/wyb/mgv
exec dsh --profile web --patch /mnt/d/wyb/mgv/integrations/dsh/dev.patch.yml --no-open "$@"

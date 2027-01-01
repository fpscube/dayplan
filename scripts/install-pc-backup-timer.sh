#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
CONFIG_ROOT="${XDG_CONFIG_HOME:-$HOME/.config}"
UNIT_DIR="$CONFIG_ROOT/systemd/user"

if ! command -v systemctl >/dev/null 2>&1 || ! systemctl --user show-environment >/dev/null 2>&1; then
  echo "Ce script nécessite une session utilisateur Linux avec systemd." >&2
  exit 1
fi

mkdir -p "$UNIT_DIR"
export DAYPLAN_PROJECT_DIR="$PROJECT_DIR"
export DAYPLAN_UNIT_FILE="$UNIT_DIR/dayplan-backup.service"
python3 - <<'PY'
import os
from pathlib import Path


def unit_escape(value: str) -> str:
    return (value.replace("\\", "\\\\")
            .replace("%", "%%")
            .replace('"', '\\"')
            .replace(" ", "\\x20")
            .replace("\t", "\\t"))


project = Path(os.environ["DAYPLAN_PROJECT_DIR"])
script = unit_escape(str(project / "scripts" / "backup-from-rockpi.sh"))
service = Path(os.environ["DAYPLAN_UNIT_FILE"])
service.write_text(
    """[Unit]
Description=Back up Dayplan from Rock Pi to this PC
After=network.target

[Service]
Type=oneshot
Environment=DAYPLAN_BACKUP_API=http://dayplan.local:5000
Environment=DAYPLAN_BACKUP_DIR=%h/dayplan-backups
ExecStart={script}
""".format(script=script),
    encoding="utf-8",
)
PY

install -m 0644 "$PROJECT_DIR/scripts/dayplan-backup.timer" "$UNIT_DIR/dayplan-backup.timer"
systemctl --user daemon-reload
systemctl --user enable --now dayplan-backup.timer
echo "Dayplan PC backup timer enabled; the first attempt starts in about five minutes."

#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
VENV_DIR="$PROJECT_DIR/.venv"
CONFIG_ROOT="${XDG_CONFIG_HOME:-$HOME/.config}"
UNIT_DIR="$CONFIG_ROOT/systemd/user"
UNIT_FILE="$UNIT_DIR/dayplan.service"

if ! command -v systemctl >/dev/null 2>&1; then
  echo "systemctl est introuvable. Ce script nécessite Linux avec systemd." >&2
  exit 1
fi

if ! systemctl --user show-environment >/dev/null 2>&1; then
  echo "Le gestionnaire systemd utilisateur n'est pas disponible pour cette session." >&2
  echo "Ouvre une session Linux utilisateur avec systemd, puis relance ce script." >&2
  exit 1
fi

echo "Préparation de l'environnement Python dans $VENV_DIR"
if [[ ! -x "$VENV_DIR/bin/python" ]]; then
  if ! python3 -m venv "$VENV_DIR"; then
    rm -rf "$VENV_DIR"
    python3 -m venv --without-pip "$VENV_DIR"
  fi
fi
if ! "$VENV_DIR/bin/python" -m pip --version >/dev/null 2>&1; then
  BOOTSTRAP_FILE="$(mktemp)"
  trap 'rm -f "$BOOTSTRAP_FILE"' EXIT
  curl -fsSL https://bootstrap.pypa.io/get-pip.py -o "$BOOTSTRAP_FILE"
  "$VENV_DIR/bin/python" "$BOOTSTRAP_FILE"
  rm -f "$BOOTSTRAP_FILE"
  trap - EXIT
fi
"$VENV_DIR/bin/python" -m pip install --upgrade pip
"$VENV_DIR/bin/python" -m pip install -r "$PROJECT_DIR/requirements.txt"

mkdir -p "$UNIT_DIR"
export DAYPLAN_PROJECT_DIR="$PROJECT_DIR"
export DAYPLAN_VENV_DIR="$VENV_DIR"
export DAYPLAN_UNIT_FILE="$UNIT_FILE"
python3 - <<'PY'
import os
from pathlib import Path


def unit_escape(value: str) -> str:
    return (value.replace("\\", "\\\\")
            .replace("%", "%%")
            .replace('"', '\\"')
            .replace(" ", "\\x20")
            .replace("\t", "\\t"))


project = unit_escape(os.environ["DAYPLAN_PROJECT_DIR"])
python = unit_escape(os.path.join(os.environ["DAYPLAN_VENV_DIR"], "bin", "waitress-serve"))
unit_file = Path(os.environ["DAYPLAN_UNIT_FILE"])
unit_file.write_text(
    """[Unit]
Description=Dayplan personal planning web app
After=network.target

[Service]
Type=simple
WorkingDirectory={project}
Environment=PYTHONUNBUFFERED=1
ExecStart={python} --listen=0.0.0.0:5000 app:app
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
""".format(project=project, python=python),
    encoding="utf-8",
)
PY

systemctl --user daemon-reload
systemctl --user enable --now dayplan.service

echo
echo "Dayplan est installé et démarré comme service utilisateur."
echo "Sur ce PC : http://127.0.0.1:5000"
echo "Sur un autre appareil du réseau : http://ADRESSE_IP_DU_PC:5000"
echo "État : systemctl --user status dayplan.service"
echo "Journaux : journalctl --user -u dayplan.service -f"

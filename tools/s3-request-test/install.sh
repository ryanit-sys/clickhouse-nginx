#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if ! command -v python3 >/dev/null || ! python3 -m venv --help >/dev/null 2>&1; then
  echo 'Install prerequisites: sudo apt-get update && sudo apt-get install -y python3 python3-venv'
  exit 1
fi
python3 -m venv .venv || { echo 'Install python3-venv with apt, then retry.'; exit 1; }
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m unittest -v test_audit.py
echo 'Ready: bash run.sh'

#!/usr/bin/env bash
set -euo pipefail
umask 077
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [[ ! -x .venv/bin/python ]]; then
  echo 'Run bash install.sh first.'
  exit 1
fi
if [[ $# -eq 0 ]]; then
  mkdir -p results
  exec .venv/bin/python test_s3.py interactive "results/run-$(date -u +%Y%m%dT%H%M%SZ)-$$.jsonl"
fi
exec .venv/bin/python test_s3.py "$@"

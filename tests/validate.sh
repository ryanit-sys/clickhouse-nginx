#!/usr/bin/env bash
set -Eeuo pipefail
cd "$(dirname "$0")/.."
for script in scripts/*.sh tests/*.sh; do bash -n "$script"; done
echo "PASS: Bash syntax"
python3 tests/contract.py
if command -v vector >/dev/null; then
    CLICKHOUSE_ENDPOINT=http://127.0.0.1:8123 CLICKHOUSE_PASSWORD=dummy vector validate --no-environment vector/vector.yaml
else
    echo "SKIP: Vector binary unavailable"
fi

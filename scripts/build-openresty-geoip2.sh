#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID -eq 0 ]] || { echo "Run as root on a build host." >&2; exit 1; }
[[ $# -ge 3 ]] || { echo "Usage: $0 OPENRESTY_SOURCE GEOIP2_MODULE_SOURCE INSTALL_PREFIX [original OpenResty configure flags...]" >&2; exit 1; }
src=$(realpath "$1")
module=$(realpath "$2")
prefix=$3
shift 3
[[ -x "$src/configure" && -f "$module/config" && "$prefix" == /* ]] || { echo "Invalid source directories or prefix." >&2; exit 1; }
for arg in "$@"; do
    case "$arg" in --prefix=*) echo "Supply prefix as the third argument, not in extra flags." >&2; exit 1;; esac
done
apt-get update
apt-get install -y build-essential libmaxminddb-dev libmaxminddb0 mmdb-bin libpcre3-dev libpcre2-dev libssl-dev zlib1g-dev
cd "$src"
./configure --prefix="$prefix" --add-module="$module" "$@"
make -j"$(nproc)"
echo "Build only: no make install or restart. Test on a replica, back up existing installation, install during maintenance."

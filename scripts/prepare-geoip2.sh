#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID -eq 0 ]] || { echo "Run as root." >&2; exit 1; }
[[ -f /etc/GeoIP.conf ]] || { echo "Create /etc/GeoIP.conf with AccountID, LicenseKey, EditionIDs GeoLite2-Country and DatabaseDirectory /usr/share/GeoIP first." >&2; exit 1; }
chmod 0600 /etc/GeoIP.conf
apt-get update
apt-get install -y geoipupdate mmdb-bin
install -d -m 0755 /usr/share/GeoIP
geoipupdate
test -r /usr/share/GeoIP/GeoLite2-Country.mmdb
mmdblookup --file /usr/share/GeoIP/GeoLite2-Country.mmdb --ip 8.8.8.8 country iso_code
echo "Check package timer/cron; if none, configure one recurring geoipupdate job."
echo "Enable --geoip2 after the Nginx module is loaded."

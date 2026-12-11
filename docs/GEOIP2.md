# OpenResty / GeoIP2 manual setup

Optional: default country provider returns XX without the module.

## Build on a replica

Record nginx -V, nginx -T, actual binary/symlink, prefix, PID file, unit and HTTP include paths privately. Back up the real binary and configuration. Obtain the exact running OpenResty release source and reviewed, pinned GeoIP2 module source.

    apt-get update
    apt-get install -y build-essential git wget libmaxminddb-dev libmaxminddb0 mmdb-bin libpcre3-dev libpcre2-dev libssl-dev zlib1g-dev
    dpkg -s libmaxminddb-dev
    ldconfig -p | grep maxminddb

From the OpenResty source directory, use the original OpenResty configure options, plus the GeoIP2 module:

    ./configure --prefix=/ACTUAL/PREFIX --add-module=/usr/local/src/ngx_http_geoip2_module [ORIGINAL_OPENRESTY_FLAGS]
    make -j$(nproc)

Replace the placeholder, preserve all existing features and custom modules. Do not paste nginx -V directly: generated internal module paths and nginx sub-prefix differ. Fix missing libmaxminddb-dev before rebuilding. Test on a replica; make install only in a maintenance window after backup. Restart (not just reload) the correct service after changing a binary. Static module needs no load_module; dynamic module must be loaded in main context. Roll back by restoring the previous binary/config and restarting.

On main the optional build helper takes the source paths, prefix and reviewed flags. It never runs make install or restarts the service.

## Country database

Install geoipupdate and mmdb-bin from trusted repositories. Create /etc/GeoIP.conf (0600):

    AccountID YOUR_ACCOUNT_ID
    LicenseKey YOUR_LICENSE_KEY
    EditionIDs GeoLite2-Country
    DatabaseDirectory /usr/share/GeoIP

In shell:

    chmod 600 /etc/GeoIP.conf
    mkdir -p /usr/share/GeoIP
    geoipupdate
    mmdblookup --file /usr/share/GeoIP/GeoLite2-Country.mmdb --ip 8.8.8.8 country iso_code

Check package timer/cron; if none, add one job (e.g. 17 3 * * 3,6 root /usr/bin/geoipupdate in /etc/cron.d/geoipupdate-s3). Avoid duplicate schedules. Never commit MaxMind credentials. The module checks database changes every 60m. If Ubuntu's geoipupdate is incompatible use MaxMind's official packages, not unsigned repos.

## Enable

Install exactly one country provider (nginx/00-s3-country-fallback.conf or nginx/00-s3-country-geoip2.conf) under the active filename 00-s3-country.conf inside the actual HTTP include directory. Install nginx/00-s3-json-log.conf in that directory. Back up both files, run nginx -t, reload correct unit or restore on failure. Do not change S3 proxy/signing configuration. On main, configure-vector.sh accepts --geoip2 once the module and database are ready. Set NGINX_CONF_DIR and NGINX_SERVICE for custom OpenResty paths.

Country uses remote_addr; configure Real IP only for trusted proxies. Forwarded-for is untrusted metadata. Path-style bucket is the first encoded path segment; virtual-host-style requires editing the commented host map to the real suffix. Access-key ID extraction supports common SigV2/SigV4 header and presigned query formats, not all auth schemes. ID is not verified identity. Never log the entire Authorization or query string. Restrict access to IDs, IPs and object paths.

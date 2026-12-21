"""Four-input S3 negative-request runner. Never modifies existing buckets."""
import collections
import csv
from contextlib import nullcontext
import datetime
import getpass
import json
import re
import time
import uuid
import warnings
from pathlib import Path
from urllib.parse import urlsplit, quote


def safe_detail(value, secrets=()):
    text = str(value)
    for secret in secrets:
        if secret:
            text = text.replace(secret, '[REDACTED]').replace(quote(secret, safe=''), '[REDACTED]')
    text = re.sub(r'(https?://)[^\s/\"\']+@', r'\1[REDACTED]@', text)
    text = re.sub(r'(https?://[^\s?\"\']+)\?[^\s\"\']+', r'\1?[REDACTED]', text)
    return ' '.join(text.split())[:1500]


def diagnose(exc, secrets=()):
    chain, seen = [], set()
    def visit(error):
        if error is None or id(error) in seen or len(chain) >= 8:
            return
        seen.add(id(error))
        chain.append(type(error).__name__ + ': ' + str(error))
        for child in (getattr(error, '__cause__', None), getattr(error, '__context__', None),
                      getattr(error, 'kwargs', {}).get('error'), getattr(error, 'reason', None)):
            if isinstance(child, BaseException):
                visit(child)
    visit(exc)
    message = safe_detail(' | '.join(chain), secrets)
    raw = ' '.join(chain).lower()
    if 'certificate_verify_failed' in raw or 'certificate verify failed' in raw:
        category, hint = 'TLS_CERTIFICATE', 'Certificate verification failed. Check expiry/hostname/CA; use --ca-bundle CA.pem or --insecure for a self-signed lab site.'
    elif 'ssl' in raw or 'tls' in raw:
        category, hint = 'TLS_HANDSHAKE', 'Check HTTPS port and TLS configuration. --insecure only skips certificate verification.'
    elif any(s in raw for s in ('gaierror', 'nameresolution', 'name or service not known', 'getaddrinfo', 'name resolution')):
        category, hint = 'DNS', 'Check DNS or /etc/hosts on this machine and the endpoint hostname.'
    elif 'proxy' in raw:
        category, hint = 'PROXY', 'Check HTTPS_PROXY/HTTP_PROXY/NO_PROXY and proxy reachability.'
    elif 'connecttimeout' in raw:
        category, hint = 'CONNECT_TIMEOUT', 'Check routing, firewall and the endpoint port (connect timeout: 10 seconds).'
    elif 'readtimeout' in raw:
        category, hint = 'READ_TIMEOUT', 'Server did not respond in time (read timeout: 30 seconds). Check gateway/RGW health.'
    elif 'refused' in raw:
        category, hint = 'CONNECTION_REFUSED', 'Check that the endpoint service is listening on the specified port.'
    else:
        category, hint = 'CONNECTION', 'Check endpoint, DNS, routing, firewall and proxy settings; see the SDK error below.'
    return dict(error_category=category, error_detail=message, error_hint=hint)


def validate_url(value):
    parsed = urlsplit(value)
    if (parsed.scheme not in ('http', 'https') or not parsed.hostname
            or parsed.username or parsed.password or parsed.query or parsed.fragment
            or parsed.path not in ('', '/')):
        raise ValueError('URL must be an S3 endpoint, e.g. https://s3.example.com (no bucket/path/query).')
    return value.rstrip('/')


class Runner:
    def __init__(self, client, output, sleep=time.sleep, secrets=(), tls_mode='verified', user='interactive', cache_requests=0):
        self.client = client
        self.output = Path(output) if output else None
        self.sleep = sleep
        self.run_id = uuid.uuid4().hex
        self.bucket = 's3-check-' + self.run_id
        self.key = 'probe.txt'
        self.rows = []
        self.created = False
        self.object_attempted = False
        self.secrets = secrets
        self.tls_mode = tls_mode
        self.user = user
        self.summary = {}
        self.cache_requests = cache_requests
        self.version_id = None
        self.versioning_enabled = False

    def call(self, phase, name, operation, expected, **params):
        from botocore.exceptions import ClientError, BotoCoreError
        row = dict(run=self.run_id, user=self.user, phase=phase, case=name,
                   started=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                   expected_statuses=expected)
        response = {}
        try:
            try:
                response = getattr(self.client, operation)(**params)
            except ClientError as exc:
                response = exc.response
            meta = response['ResponseMetadata']
            headers = {k.lower(): str(v) for k, v in meta.get('HTTPHeaders', {}).items()}
            cache_headers = {k: safe_detail(v, self.secrets) for k, v in headers.items()
                             if k in ('x-cache-status', 'x-cache', 'x-proxy-cache', 'x-s3-cache', 'cf-cache-status')}
            states = {v.strip().upper() for v in cache_headers.values()}
            known = {'HIT', 'MISS', 'BYPASS', 'EXPIRED', 'STALE', 'UPDATING', 'REVALIDATED', 'DYNAMIC'}
            row['cache_status'] = next(iter(states)) if len(states) == 1 and states <= known else 'UNKNOWN'
            row['cache_headers'] = cache_headers
            row.update(status=meta['HTTPStatusCode'], rid=meta.get('RequestId', ''),
                       error_code=response.get('Error', {}).get('Code'),
                       edge_request_id=meta.get('HTTPHeaders', {}).get('x-request-id', ''))
            if response.get('Error'):
                row['error_detail'] = safe_detail(response['Error'].get('Message', ''), self.secrets)
                row['error_category'] = safe_detail(response['Error'].get('Code', 'S3_ERROR'), self.secrets)
            body = response.get('Body')
            if phase == 'cache':
                row['body_ok'] = False
            if hasattr(body, 'read'):
                try:
                    total, body_matches = 0, True
                    payload = b'S3 acceptance probe\n'
                    while True:
                        chunk = body.read(65536)
                        if not chunk:
                            break
                        if phase == 'cache':
                            body_matches = body_matches and chunk == payload[total:total + len(chunk)]
                            total += len(chunk)
                    if phase == 'cache':
                        row['body_ok'] = body_matches and total == len(payload)
                        row['body_bytes'] = total
                finally:
                    body.close()
        except (BotoCoreError, OSError) as exc:
            row['transport_error'] = type(exc).__name__
            row.update(diagnose(exc, self.secrets))
        row['status_ok'] = row.get('status') in expected and not row.get('transport_error') and row.get('body_ok', True)
        if phase == 'cache' and row.get('status') == 200 and row.get('body_ok') is False and not row.get('transport_error'):
            row.update(error_category='PAYLOAD_MISMATCH', error_detail='GET body does not match the uploaded test object.')
        self.rows.append(row)
        if self.log:
            self.log.write(json.dumps(row) + '\n')
            self.log.flush()
        return row, response

    def execute(self, count):
        if count < 0 or self.cache_requests < 0 or count + self.cache_requests < 1:
            raise ValueError('Counts must be nonnegative; request at least one error or cache GET.')
        summary_path = self.output.with_suffix('.summary.json') if self.output else None
        csv_path = self.output.with_suffix('.csv') if self.output else None
        if self.output:
            for path in (self.output, summary_path, csv_path):
                if path.exists():
                    raise FileExistsError(path)
            self.output.parent.mkdir(parents=True, exist_ok=True)
        aborted = None
        with (self.output.open('x', encoding='utf-8') if self.output else nullcontext(None)) as self.log:
            try:
                row, response = self.call('setup', 'discover', 'list_buckets', [200])
                if row.get('transport_error') or row.get('error_code') in (
                        'InvalidAccessKeyId', 'SignatureDoesNotMatch', 'ExpiredToken', 'InvalidToken'):
                    aborted = 'Connection or credential failure; no error workload sent.'
                else:
                    # Owner.ID is a canonical identifier, not proof of the RGW UID.
                    owner = response.get('Owner', {}).get('ID')
                    row, _ = self.call('setup', 'create-test-bucket', 'create_bucket', [200], Bucket=self.bucket)
                    self.created = row['status_ok']
                    ready = False
                    if self.created:
                        if self.cache_requests:
                            version_row, _ = self.call('setup', 'enable-test-versioning', 'put_bucket_versioning', [200],
                                                       Bucket=self.bucket, VersioningConfiguration={'Status': 'Enabled'})
                            self.versioning_enabled = version_row['status_ok']
                        self.object_attempted = True
                        row, put_response = self.call('setup', 'put-probe', 'put_object', [200],
                                           Bucket=self.bucket, Key=self.key, Body=b'S3 acceptance probe\n')
                        self.version_id = put_response.get('VersionId')
                        ready = row['status_ok']
                    else:
                        # A random missing key is read-only even when using an existing bucket.
                        buckets = response.get('Buckets', [])
                        if buckets:
                            self.bucket = sorted(b['Name'] for b in buckets)[0]
                    if self.cache_requests and not ready:
                        print('Cache test skipped: could not create the private test object.')
                    if ready:
                        for number in range(self.cache_requests):
                            cache_row, _ = self.call('cache', 'cold-get' if number == 0 else 'repeat-get',
                                                      'get_object', [200], Bucket=self.bucket, Key=self.key)
                            if cache_row.get('transport_error'):
                                aborted = 'Transport failure; stopped without retrying.'
                                break
                            if (number + 1) % 100 == 0 or number + 1 == self.cache_requests:
                                print(f'Cache GET requests: {number + 1}/{self.cache_requests}')
                            self.sleep(0.1)
                    for number in range(0 if aborted else count):
                        choice = number % 3 if ready else 0
                        params = dict(Bucket=self.bucket, Key=self.key)
                        if choice == 0:
                            params['Key'] = 's3-check-missing/' + self.run_id + '/' + str(number)
                            name, expected = 'missing-object', [403, 404]
                        elif choice == 1:
                            params['Range'] = 'bytes=999999-'
                            name, expected = 'invalid-range', [416]
                        else:
                            params['IfMatch'] = '"s3-check-never-match-' + self.run_id + '"'
                            name, expected = 'precondition-failed', [412]
                        row, _ = self.call('workload', name, 'get_object', expected, **params)
                        if (number + 1) % 100 == 0 or number + 1 == count:
                            print(f'Error requests: {number + 1}/{count}')
                        if row.get('transport_error'):
                            aborted = 'Transport failure; stopped without retrying.'
                            break
                        self.sleep(0.1)
            except KeyboardInterrupt:
                aborted = 'Interrupted by user.'
            finally:
                if self.created:
                    if self.object_attempted:
                        if self.versioning_enabled and not self.version_id:
                            print('Cleanup: no version ID returned; retained test object for inspection.')
                        else:
                            delete_params = dict(Bucket=self.bucket, Key=self.key)
                            if self.version_id:
                                delete_params['VersionId'] = self.version_id
                            self.call('cleanup', 'delete-probe', 'delete_object', [204], **delete_params)
                    self.call('cleanup', 'delete-test-bucket', 'delete_bucket', [204], Bucket=self.bucket)
        workload = [r for r in self.rows if r['phase'] == 'workload']
        errors = sum(400 <= r.get('status', 0) <= 599 for r in workload)
        cleanup_ok = all(r['status_ok'] for r in self.rows if r['phase'] == 'cleanup')
        cache_rows = [r for r in self.rows if r['phase'] == 'cache']
        cache_counts = dict(collections.Counter(r.get('cache_status', 'UNKNOWN') for r in cache_rows))
        cache_observation = ('HIT_AND_MISS_OBSERVED' if all(any(r['status_ok'] and r.get('cache_status') == status
                             for r in cache_rows) for status in ('HIT', 'MISS')) else 'HIT_AND_MISS_NOT_CONFIRMED') if self.cache_requests else 'NOT_REQUESTED'
        summary = dict(run=self.run_id, user=self.user, requested_errors=count, attempted=len(workload),
                       actual_http_errors=errors, expected_cases_passed=sum(r['status_ok'] for r in workload),
                       workload_statuses=dict(collections.Counter(str(r.get('status', 'transport_error')) for r in workload)),
                       setup_requests=sum(r['phase'] == 'setup' for r in self.rows),
                       cleanup_requests=sum(r['phase'] == 'cleanup' for r in self.rows),
                       total_sdk_operations=len(self.rows), cleanup_ok=cleanup_ok,
                       bucket=self.bucket, created_bucket=self.created,
                       canonical_owner_id=locals().get('owner'),
                       aborted=aborted, tls_mode=self.tls_mode,
                       requested_cache_gets=self.cache_requests, cache_attempted=len(cache_rows),
                       cache_statuses=cache_counts, cache_observation=cache_observation,
                       versioning_enabled=self.versioning_enabled, object_version_id=self.version_id)
        diagnostics = list({(r.get('error_category'), r.get('error_detail'), r.get('error_hint')): dict(
            category=r.get('error_category'), detail=r.get('error_detail'), hint=r.get('error_hint'))
            for r in self.rows if not r['status_ok'] and r.get('error_category')}.values())
        summary['diagnostics'] = diagnostics
        self.summary = summary
        groups = collections.Counter((r['phase'], r['case'], str(r.get('status', 'NETWORK')),
                                      r.get('cache_status', 'UNKNOWN') if r['phase'] == 'cache' else '-',
                                      'YES' if r['status_ok'] else 'NO') for r in self.rows)
        table_rows = [(phase, case, status, cache, count, ok) for (phase, case, status, cache, ok), count in groups.items()]
        print('\nRun:', self.run_id)
        print('Canonical owner ID:', locals().get('owner') or 'Unavailable')
        print('Bucket:', self.bucket)
        print('TLS:', self.tls_mode)
        print_table(('Phase', 'Case', 'HTTP', 'Cache', 'Count', 'Expected'), table_rows)
        if self.cache_requests:
            print('Cache observation:', cache_observation)
            print(f'Cache GETs: {len(cache_rows)}/{self.cache_requests}; observed states: {cache_counts}')
            print('UNKNOWN = no unambiguous cache header. Signed requests can be BYPASS under public-only cache rules.')
        print(f'Requested errors: {count} | Workload attempts: {len(workload)} | Actual HTTP errors: {errors}')
        print(f'Total SDK operations (including setup/cleanup): {len(self.rows)}')
        print('Cleanup:', ('OK' if self.created else 'Not needed') if cleanup_ok else 'FAILED - inspect bucket ' + self.bucket)
        if aborted:
            print(aborted)
        for item in diagnostics:
            print('\nError:', item['category'])
            print('Detail:', item['detail'])
            if item['hint']:
                print('Action:', item['hint'])
        if self.output:
            with summary_path.open('x', encoding='utf-8') as out:
                json.dump(summary, out, indent=2)
            with csv_path.open('x', encoding='utf-8', newline='') as out:
                writer = csv.writer(out)
                writer.writerow(('Phase', 'Case', 'HTTP', 'Cache', 'Count', 'Expected'))
                writer.writerows(table_rows)
            print('Saved:', self.output, summary_path, csv_path)
        else:
            print('No files saved. Use --save to save results.')
        return (not aborted and len(workload) == count and errors == count and cleanup_ok
                and all(r['status_ok'] for r in workload) and len(cache_rows) == self.cache_requests
                and all(r['status_ok'] for r in cache_rows))


def print_table(headers, rows):
    data = [tuple(str(value) for value in row) for row in (headers, *rows)]
    widths = [max(len(row[i]) for row in data) for i in range(len(headers))]
    for index, row in enumerate(data):
        print(' | '.join(value.ljust(widths[i]) for i, value in enumerate(row)))
        if index == 0:
            print('-+-'.join('-' * width for width in widths))


def interactive(output=None, insecure=None, ca_bundle=None, cache_requests=0):
    if insecure and ca_bundle:
        raise ValueError('--insecure and --ca-bundle cannot be combined.')
    if ca_bundle and not Path(ca_bundle).is_file():
        raise ValueError('CA bundle file does not exist: ' + ca_bundle)
    endpoint = validate_url(input('URL: ').strip())
    if insecure is None and not ca_bundle and endpoint.startswith('https://'):
        while True:
            answer = input('Skip TLS certificate verification? [y/N]: ').strip().lower()
            if answer in ('', 'n', 'no', 'y', 'yes'):
                insecure = answer in ('y', 'yes')
                break
            print('Enter y or n (Enter = no).')
    access = getpass.getpass('Access key: ').strip()
    secret = getpass.getpass('Private key (S3 Secret key): ').strip()
    count = int(input('Number of error requests: ').strip())
    if cache_requests is None:
        cache_requests = int(input('Number of cache GET requests [10]: ').strip() or '10')
    if not access or not secret or count < 0 or cache_requests < 0 or count + cache_requests < 1:
        raise ValueError('Keys must be nonempty; counts must be nonnegative and their sum positive.')
    ok, _ = run_user(endpoint, access, secret, count, output, insecure, ca_bundle, cache_requests=cache_requests)
    return ok


def run_user(endpoint, access, secret, count, output=None, insecure=False, ca_bundle=None,
             user='interactive', announce_tls=True, cache_requests=0):
    import boto3
    from botocore.config import Config
    from urllib3.exceptions import InsecureRequestWarning
    client = boto3.client('s3', endpoint_url=endpoint, aws_access_key_id=access,
                          verify=False if insecure else (ca_bundle or None),
                          aws_secret_access_key=secret, aws_session_token='', region_name='us-east-1',
                          config=Config(signature_version='s3v4', retries={'total_max_attempts': 1},
                                        connect_timeout=10, read_timeout=30,
                                        request_checksum_calculation='when_required',
                                        response_checksum_validation='when_required',
                                        s3={'addressing_style': 'path'}))
    print('Automatic setup, up to 10 workload requests/second, then cleanup.')
    print('Setup and cleanup operations are counted separately.')
    mode = 'INSECURE (certificate verification disabled)' if insecure else ('verified with custom CA' if ca_bundle else 'verified')
    if insecure and announce_tls:
        print('TLS certificate verification disabled for this run.')
    runner = Runner(client, output, secrets=(access, secret), tls_mode=mode, user=user, cache_requests=cache_requests)
    try:
        with warnings.catch_warnings():
            if insecure:
                warnings.simplefilter('ignore', InsecureRequestWarning)
            ok = runner.execute(count)
        return ok, runner.summary
    finally:
        client.close()

"""Validated JSON configuration for sequential multi-user runs."""
import json
import re
from pathlib import Path
from auto_s3 import print_table, run_user, validate_url


def load_config(filename):
    path = Path(filename)
    try:
        config = json.loads(path.read_text(encoding='utf-8-sig'))
    except json.JSONDecodeError as exc:
        raise ValueError(f'Invalid JSON at line {exc.lineno}, column {exc.colno}.') from None
    if not isinstance(config, dict) or set(config) - {'url', 'insecure', 'ca_bundle', 'error_requests', 'cache_requests', 'users'}:
        raise ValueError('Config must contain url, users and optional insecure, ca_bundle, error_requests, cache_requests.')
    if not isinstance(config.get('url'), str):
        raise ValueError('Config url must be a string.')
    endpoint = validate_url(config['url'])
    insecure = config.get('insecure', False)
    if not isinstance(insecure, bool):
        raise ValueError('Config insecure must be true or false, not a string.')
    ca = config.get('ca_bundle')
    if ca is not None:
        if not isinstance(ca, str) or not ca.strip() or insecure:
            raise ValueError('ca_bundle must be a file path and cannot be combined with insecure=true.')
        ca_path = Path(ca)
        if not ca_path.is_absolute():
            ca_path = path.resolve().parent / ca_path
        if not ca_path.is_file():
            raise ValueError('Configured CA bundle does not exist.')
        ca = str(ca_path)
    users = config.get('users')
    if not isinstance(users, list) or not users:
        raise ValueError('Config users must be a nonempty list.')
    prepared, names = [], set()
    for index, item in enumerate(users, 1):
        if not isinstance(item, dict) or set(item) - {'name', 'access_key', 'private_key', 'error_requests', 'cache_requests'}:
            raise ValueError(f'User #{index}: allowed fields are name, access_key, private_key, error_requests, cache_requests.')
        name = item.get('name', f'user-{index:03d}')
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_.-]{1,64}', name) or name in names:
            raise ValueError(f'User #{index}: name must be unique and contain only letters, digits, dot, dash or underscore (1-64 characters).')
        names.add(name)
        access, secret = item.get('access_key'), item.get('private_key')
        if not all(isinstance(key, str) and key.strip() for key in (access, secret)):
            raise ValueError(f'User #{index}: access_key and private_key must be nonempty strings.')
        count = item.get('error_requests', config.get('error_requests', 0))
        cache = item.get('cache_requests', config.get('cache_requests', 0))
        if type(count) is not int or type(cache) is not int or min(count, cache) < 0 or count + cache < 1:
            raise ValueError(f'User #{index}: error_requests and cache_requests must be nonnegative integers with a positive sum.')
        prepared.append(dict(user=name, access=access, secret=secret, count=count, cache_requests=cache))
    return dict(endpoint=endpoint, insecure=insecure, ca_bundle=ca, users=prepared)


def run_config(filename, output=None):
    config = load_config(filename)  # Validate every user before sending any request.
    paths = []
    for index in range(1, len(config['users']) + 1):
        path = Path(output).with_name(Path(output).stem + f'-user-{index:03d}.jsonl') if output else None
        if path:
            for candidate in (path, path.with_suffix('.summary.json'), path.with_suffix('.csv')):
                if candidate.exists():
                    raise FileExistsError(candidate)
        paths.append(path)
    if config['insecure']:
        print('TLS certificate verification disabled for this run.')
    results = []
    for item, path in zip(config['users'], paths):
        print('\n=== User:', item['user'], '===')
        ok, summary = run_user(config['endpoint'], output=path, insecure=config['insecure'],
                               ca_bundle=config['ca_bundle'], announce_tls=False, **item)
        results.append((item['user'], item['count'], summary.get('attempted', 0),
                        summary.get('actual_http_errors', 0), summary.get('cache_attempted', 0),
                        summary.get('cache_observation', 'NOT_REQUESTED'), 'PASS' if ok else 'FAIL'))
        if summary.get('aborted') == 'Interrupted by user.':
            print('Batch interrupted; remaining users were not started.')
            break
    print('\nBatch results')
    print_table(('User', 'Requested errors', 'Attempts', 'HTTP errors', 'Cache GETs', 'Cache observation', 'Requests'), results)
    return len(results) == len(config['users']) and all(row[-1] == 'PASS' for row in results)

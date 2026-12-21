"""Run manifest cases or audit a JSONEachRow export. Credentials stay in AWS profiles."""
import argparse, json, uuid, datetime, collections, sys, getpass
from pathlib import Path

def run(config, output):
    import boto3
    from botocore.config import Config
    from botocore.exceptions import ClientError
    run_id = uuid.uuid4().hex
    all_ok = True
    with open(output, 'x', encoding='utf-8') as out:
        for case in config['cases']:
            session = (boto3.Session(**config['_credentials'][case['profile']])
                       if '_credentials' in config else boto3.Session(profile_name=case['profile']))
            client = session.client(
                's3', endpoint_url=config['endpoint'], region_name=config.get('region', 'us-east-1'),
                config=Config(retries={'total_max_attempts': 1}, connect_timeout=10,
                              read_timeout=30, s3={'addressing_style': 'path'}))
            params = dict(case['params'])
            for key, value in params.items():
                if isinstance(value, str):
                    params[key] = value.replace('{run}', run_id)
            row = dict(case=case['name'], run=run_id, site=config['site'],
                       cluster=config['cluster'], gateway=config['gateway'],
                       expected_status=case['status'], expected_uid=case['uid'],
                       started=datetime.datetime.now(datetime.timezone.utc).isoformat())
            try:
                try:
                    response = getattr(client, case['operation'])(**params)
                except ClientError as exc:
                    response = exc.response
                meta = response['ResponseMetadata']
                row.update(status=meta['HTTPStatusCode'], rid=meta.get('RequestId', ''))
                if 'Body' in response and hasattr(response['Body'], 'close'):
                    response['Body'].close()
            except Exception as exc:
                row['transport_error'] = type(exc).__name__
            row['status_ok'] = row.get('status') == row['expected_status']
            all_ok = all_ok and row['status_ok']
            out.write(json.dumps(row) + '\n')
            out.flush()
            print(case['name'], row.get('status', row.get('transport_error')), row['status_ok'])
    return all_ok and bool(config['cases'])

def audit(manifest, events):
    index = collections.defaultdict(list)
    for e in events:
        index[tuple(e.get(k, '') for k in ('site','cluster','gateway','rid'))].append(e)
    results = []
    for m in manifest:
        key = tuple(m.get(k, '') for k in ('site','cluster','gateway','rid'))
        matches = index[key] if m.get('rid') not in ('', '-') else []
        ok = (m['status_ok'] and len(matches) == 1
              and matches[0]['user_id'] == m['expected_uid']
              and int(matches[0]['status']) == m['status'])
        results.append(dict(case=m['case'], passed=ok, matches=len(matches),
                            expected_uid=m['expected_uid'],
                            actual_uids=[e['user_id'] for e in matches]))
    return results

def lines(path):
    return [json.loads(s) for s in Path(path).read_text(encoding='utf-8-sig').splitlines() if s.strip()]

def interactive(output):
    config = {k: input(k + ': ').strip() for k in ('endpoint','site','cluster','gateway')}
    if not config['endpoint'].startswith(('https://', 'http://')):
        raise ValueError('Endpoint must start with http:// or https://')
    bucket = input('Existing private test bucket owned by user A: ').strip()
    count = int(input('Number of measured requests (at least 6): '))
    if count < 6:
        raise ValueError('At least 6 requests required')
    config['_credentials'] = {}
    uids = {}
    for profile in ('A', 'B'):
        uids[profile] = input('Exact RGW UID for user ' + profile + ': ').strip()
        config['_credentials'][profile] = dict(
            aws_access_key_id=getpass.getpass('Access key ' + profile + ': '),
            aws_secret_access_key=getpass.getpass('Secret key ' + profile + ': '))
    key = 's3-acceptance/{run}/probe.txt'
    templates = [
        ('put-A', 'A', 'put_object', {'Bucket':bucket,'Key':key,'Body':'S3 acceptance'},200,uids['A']),
        ('get-A', 'A', 'get_object', {'Bucket':bucket,'Key':key},200,uids['A']),
        ('range-A', 'A', 'get_object', {'Bucket':bucket,'Key':key,'Range':'bytes=0-1'},206,uids['A']),
        ('missing-A', 'A', 'get_object', {'Bucket':bucket,'Key':key+'.missing'},404,uids['A']),
        ('denied-B', 'B', 'get_object', {'Bucket':bucket,'Key':key},403,uids['B']),
        ('range-invalid-A','A','get_object',{'Bucket':bucket,'Key':key,'Range':'bytes=99999-'},416,uids['A'])]
    config['cases'] = [dict(name=f'{i+1}-{t[0]}',profile=t[1],operation=t[2],params=t[3],status=t[4],uid=t[5])
                       for i in range(count) for t in [templates[i % len(templates)]]]
    print('Sequential requests, retries disabled. The unique test object is retained for inspection.')
    return run(config, output)

if __name__ == '__main__':
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest='command', required=True)
    r = sub.add_parser('run'); r.add_argument('config'); r.add_argument('output')
    a = sub.add_parser('audit'); a.add_argument('manifest'); a.add_argument('events')
    i = sub.add_parser('interactive'); i.add_argument('output')
    args = p.parse_args()
    if args.command == 'interactive':
        sys.exit(0 if interactive(args.output) else 1)
    elif args.command == 'run':
        sys.exit(0 if run(json.loads(Path(args.config).read_text(encoding='utf-8-sig')), args.output) else 1)
    else:
        result = audit(lines(args.manifest), lines(args.events))
        print(json.dumps(result, indent=2, ensure_ascii=False))
        sys.exit(0 if result and all(r['passed'] for r in result) else 1)

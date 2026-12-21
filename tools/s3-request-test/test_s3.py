"""CLI for the automatic S3 request tester."""
import argparse
import datetime
import os
import sys
from auto_s3 import interactive


def main():
    parser = argparse.ArgumentParser(description='S3 tester: URL, Access key, Private key, error count.')
    parser.add_argument('--config', metavar='users.json', help='Run users from a JSON file without interactive prompts.')
    parser.add_argument('--cache-requests', type=int, metavar='N', help='Cache GET count (otherwise prompted in interactive mode).')
    parser.add_argument('--save', nargs='?', const='AUTO', metavar='FILE.jsonl',
                        help='Save JSONL, summary JSON and CSV (default: results/run-TIMESTAMP-PID.jsonl).')
    tls = parser.add_mutually_exclusive_group()
    tls.add_argument('--insecure', action='store_true', default=None, help='Skip TLS certificate verification without prompting.')
    tls.add_argument('--ca-bundle', metavar='CA.pem', help='Verify TLS using a custom CA bundle.')
    args = parser.parse_args()
    if args.config and (args.insecure is not None or args.ca_bundle or args.cache_requests is not None):
        parser.error('With --config, set TLS and cache_requests inside the JSON file.')
    if args.cache_requests is not None and args.cache_requests < 0:
        parser.error('--cache-requests must be nonnegative.')
    output = args.save
    if output == 'AUTO':
        stamp = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        output = f'results/run-{stamp}-{os.getpid()}.jsonl'
    if output and not output.endswith('.jsonl'):
        parser.error('--save filename must end in .jsonl')
    os.umask(0o077)
    try:
        if args.config:
            from batch_s3 import run_config
            return 0 if run_config(args.config, output) else 1
        return 0 if interactive(output, insecure=args.insecure, ca_bundle=args.ca_bundle, cache_requests=args.cache_requests) else 1
    except (ValueError, OSError) as exc:
        print(f'Cannot run: {exc}', file=sys.stderr)
        return 2
    except (KeyboardInterrupt, EOFError):
        print('Cancelled.', file=sys.stderr)
        return 130


if __name__ == '__main__':
    sys.exit(main())

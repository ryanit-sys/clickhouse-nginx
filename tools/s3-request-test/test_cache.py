import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import boto3
from botocore.response import StreamingBody
from botocore.stub import Stubber, ANY
from auto_s3 import Runner, interactive
from batch_s3 import load_config


def response(status=200, headers=None):
    return {'ResponseMetadata': {'HTTPStatusCode': status, 'RequestId': 'test-rid', 'HTTPHeaders': headers or {}}}


class CacheTests(unittest.TestCase):
    def run_cache(self, headers, payload=b'S3 acceptance probe\n', versioning=True):
        client = boto3.client('s3', region_name='us-east-1', aws_access_key_id='test', aws_secret_access_key='test')
        runner = Runner(client, None, sleep=lambda _: None, cache_requests=len(headers))
        bucket = runner.bucket
        with Stubber(client) as stub:
            stub.add_response('list_buckets', dict(response(), Buckets=[]), {})
            stub.add_response('create_bucket', response(), {'Bucket': bucket})
            params = {'Bucket': bucket, 'VersioningConfiguration': {'Status': 'Enabled'}}
            if versioning:
                stub.add_response('put_bucket_versioning', response(), params)
            else:
                stub.add_client_error('put_bucket_versioning', service_error_code='AccessDenied', http_status_code=403, expected_params=params)
            put = dict(response(), VersionId='version-one') if versioning else response()
            stub.add_response('put_object', put, {'Bucket': bucket, 'Key': 'probe.txt', 'Body': ANY})
            streams = []
            for header in headers:
                stream = io.BytesIO(payload)
                streams.append(stream)
                stub.add_response('get_object', dict(response(headers=header), Body=StreamingBody(stream, len(payload))),
                                  {'Bucket': bucket, 'Key': 'probe.txt'})
            delete = {'Bucket': bucket, 'Key': 'probe.txt'}
            if versioning:
                delete['VersionId'] = 'version-one'
            stub.add_response('delete_object', response(204), delete)
            stub.add_response('delete_bucket', response(204), {'Bucket': bucket})
            with contextlib.redirect_stdout(io.StringIO()):
                ok = runner.execute(0)
            stub.assert_no_pending_responses()
            self.assertTrue(all(stream.closed for stream in streams))
        return ok, runner.summary

    def test_real_headers_full_body_and_version_cleanup(self):
        ok, summary = self.run_cache([{'X-Cache-Status': 'MISS'}, {'x-cache-status': 'HIT'}, {'x-cache-status': 'HIT'}])
        self.assertTrue(ok)
        self.assertEqual(summary['cache_statuses'], {'MISS': 1, 'HIT': 2})
        self.assertEqual(summary['cache_observation'], 'HIT_AND_MISS_OBSERVED')
        self.assertEqual(summary['actual_http_errors'], 0)

    def test_missing_or_conflicting_headers_never_inferred(self):
        ok, summary = self.run_cache([{}, {'x-cache': 'HIT', 'x-cache-status': 'MISS'}])
        self.assertTrue(ok)
        self.assertEqual(summary['cache_statuses'], {'UNKNOWN': 2})
        self.assertEqual(summary['cache_observation'], 'HIT_AND_MISS_NOT_CONFIRMED')

    def test_bad_body_not_confirmed(self):
        ok, summary = self.run_cache([{'x-cache': 'MISS'}, {'x-cache': 'HIT'}], b'wrong data')
        self.assertFalse(ok)
        self.assertEqual(summary['cache_observation'], 'HIT_AND_MISS_NOT_CONFIRMED')

    def test_versioning_denied_keeps_bypass_observation(self):
        ok, summary = self.run_cache([{'x-cache': 'BYPASS'}, {'x-cache': 'BYPASS'}], versioning=False)
        self.assertTrue(ok)
        self.assertFalse(summary['versioning_enabled'])
        self.assertEqual(summary['cache_statuses'], {'BYPASS': 2})

    def test_config_cache_only_and_default_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'config.json'
            data = dict(url='https://s3.example.com', cache_requests=10, users=[
                dict(access_key='a', private_key='b'), dict(access_key='c', private_key='d', cache_requests=2)])
            path.write_text(json.dumps(data))
            config = load_config(path)
            self.assertEqual([user['cache_requests'] for user in config['users']], [10, 2])
            self.assertEqual(config['users'][0]['count'], 0)

    def test_interactive_cache_prompt_default(self):
        with patch('builtins.input', side_effect=['https://s3.example.com', 'n', '0', '']), \
             patch('getpass.getpass', side_effect=['a', 'b']), patch('auto_s3.run_user', return_value=(True, {})) as run:
            self.assertTrue(interactive(cache_requests=None))
            self.assertEqual(run.call_args.kwargs['cache_requests'], 10)


if __name__ == '__main__':
    unittest.main()

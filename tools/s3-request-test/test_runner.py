import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import boto3
from botocore.stub import Stubber, ANY
from botocore.exceptions import EndpointConnectionError
from auto_s3 import Runner, interactive, validate_url


def response(status):
    return {'ResponseMetadata': {'HTTPStatusCode': status, 'RequestId': 'request-' + str(status)}}


class RunnerTests(unittest.TestCase):
    def client(self):
        return boto3.client('s3', region_name='us-east-1', aws_access_key_id='test', aws_secret_access_key='test')

    def test_success_exact_count_save_and_cleanup(self):
        client = self.client()
        with tempfile.TemporaryDirectory() as tmp, Stubber(client) as stub:
            runner = Runner(client, str(Path(tmp) / 'run.jsonl'), sleep=lambda _: None)
            b = runner.bucket
            stub.add_response('list_buckets', dict(response(200), Buckets=[], Owner={'ID': 'canonical-id'}), {})
            stub.add_response('create_bucket', response(200), {'Bucket': b})
            stub.add_response('put_object', response(200), {'Bucket': b, 'Key': 'probe.txt', 'Body': ANY})
            for number, code in enumerate((404, 416, 412, 404)):
                params = {'Bucket': b, 'Key': 'probe.txt'}
                if code == 404:
                    params['Key'] = f's3-check-missing/{runner.run_id}/{number}'
                elif code == 416:
                    params['Range'] = 'bytes=999999-'
                else:
                    params['IfMatch'] = '"s3-check-never-match-' + runner.run_id + '"'
                stub.add_client_error('get_object', service_error_code=str(code), http_status_code=code, expected_params=params)
            stub.add_response('delete_object', response(204), {'Bucket': b, 'Key': 'probe.txt'})
            stub.add_response('delete_bucket', response(204), {'Bucket': b})
            with contextlib.redirect_stdout(io.StringIO()) as stdout:
                self.assertTrue(runner.execute(4))
            stub.assert_no_pending_responses()
            summary = json.loads((Path(tmp) / 'run.summary.json').read_text())
            self.assertEqual(summary['actual_http_errors'], 4)
            self.assertEqual(summary['total_sdk_operations'], 9)
            self.assertIn('HTTP', stdout.getvalue())
            self.assertEqual(len((Path(tmp) / 'run.jsonl').read_text().splitlines()), 9)
            self.assertTrue((Path(tmp) / 'run.csv').exists())

    def test_read_only_fallback_no_files(self):
        client = self.client()
        with Stubber(client) as stub:
            runner = Runner(client, None, sleep=lambda _: None)
            stub.add_response('list_buckets', dict(response(200), Buckets=[{'Name': 'existing'}]), {})
            stub.add_client_error('create_bucket', service_error_code='AccessDenied', http_status_code=403,
                                  expected_params={'Bucket': runner.bucket})
            stub.add_client_error('get_object', service_error_code='NoSuchKey', http_status_code=404,
                                  expected_params={'Bucket': 'existing', 'Key': ANY})
            with contextlib.redirect_stdout(io.StringIO()), patch.object(Path, 'open', side_effect=AssertionError('No files allowed')):
                self.assertTrue(runner.execute(1))
            stub.assert_no_pending_responses()
            self.assertFalse(runner.created)

    def test_bad_credentials_abort(self):
        client = self.client()
        with Stubber(client) as stub:
            stub.add_client_error('list_buckets', service_error_code='InvalidAccessKeyId', http_status_code=403)
            runner = Runner(client, None)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertFalse(runner.execute(10))
            self.assertEqual(len(runner.rows), 1)

    def test_unexpected_success_does_not_count_as_error(self):
        client = self.client()
        with Stubber(client) as stub:
            runner = Runner(client, None, sleep=lambda _: None)
            stub.add_response('list_buckets', dict(response(200), Buckets=[]), {})
            stub.add_client_error('create_bucket', service_error_code='AccessDenied', http_status_code=403)
            stub.add_response('get_object', response(200), {'Bucket': runner.bucket, 'Key': ANY})
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertFalse(runner.execute(1))
            self.assertIn('Actual HTTP errors: 0', out.getvalue())

    def test_transport_failure_is_not_http_error(self):
        client = self.client()
        with patch.object(client, 'list_buckets', side_effect=EndpointConnectionError(endpoint_url='https://example.com')):
            with contextlib.redirect_stdout(io.StringIO()):
                runner = Runner(client, None)
                self.assertFalse(runner.execute(3))
            self.assertNotIn('status', runner.rows[0])

    def test_https_inputs_include_certificate_choice(self):
        with patch('builtins.input', side_effect=['https://s3.example.com', '', '5']) as ordinary, \
             patch('getpass.getpass', side_effect=['access', 'secret']) as hidden, \
             patch('boto3.client'), patch.object(Runner, 'execute', return_value=True) as execute, \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(interactive())
            self.assertEqual(ordinary.call_count + hidden.call_count, 5)
            execute.assert_called_once_with(5)

    def test_url_validation(self):
        self.assertEqual(validate_url('https://s3.example.com/'), 'https://s3.example.com')
        for value in ('s3.example.com', 'https://u:p@host', 'https://host/bucket', 'https://host?key=secret'):
            with self.assertRaises(ValueError):
                validate_url(value)


if __name__ == '__main__':
    unittest.main()

import contextlib
import io
import json
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import unittest
import warnings
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import boto3
from botocore.config import Config
from botocore.exceptions import SSLError, EndpointConnectionError, ReadTimeoutError
from auto_s3 import diagnose, interactive, Runner


class DiagnosticsTests(unittest.TestCase):
    def test_interactive_tls_choice(self):
        for answer, expected in (('', None), ('n', None), ('y', False), ('YES', False)):
            with self.subTest(answer=answer), \
                 patch('builtins.input', side_effect=['https://s3.example.com', answer, '1']), \
                 patch('getpass.getpass', side_effect=['access', 'secret']), \
                 patch('boto3.client') as factory, patch.object(Runner, 'execute', return_value=True), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertTrue(interactive())
                self.assertIs(factory.call_args.kwargs['verify'], expected)

    def test_invalid_choice_reprompts(self):
        with patch('builtins.input', side_effect=['https://s3.example.com', 'maybe', 'y', '1']), \
             patch('getpass.getpass', side_effect=['access', 'secret']), \
             patch('boto3.client') as factory, patch.object(Runner, 'execute', return_value=True), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(interactive())
            self.assertIs(factory.call_args.kwargs['verify'], False)

    def test_no_tls_question_for_http_or_explicit_ca(self):
        with tempfile.TemporaryDirectory() as tmp:
            ca = Path(tmp) / 'ca.pem'
            ca.touch()
            for url, bundle in (('http://s3.example.com', None), ('https://s3.example.com', str(ca))):
                with patch('builtins.input', side_effect=[url, '1']) as ordinary, \
                     patch('getpass.getpass', side_effect=['access', 'secret']), \
                     patch('boto3.client') as factory, patch.object(Runner, 'execute', return_value=True), \
                     contextlib.redirect_stdout(io.StringIO()):
                    self.assertTrue(interactive(ca_bundle=bundle))
                    self.assertEqual(factory.call_args.kwargs['verify'], bundle)
                    self.assertEqual(ordinary.call_count, 2)

    def test_nested_dns_and_redaction(self):
        error = EndpointConnectionError(endpoint_url='https://user:password@example.com/?token=secret',
                                        error=socket.gaierror(-2, 'Name or service not known'))
        item = diagnose(error, ('password', 'secret'))
        self.assertEqual(item['error_category'], 'DNS')
        self.assertNotIn('password', item['error_detail'])
        self.assertNotIn('secret', item['error_detail'])
        self.assertNotIn('token=', item['error_detail'])

    def test_certificate_and_timeout_classification(self):
        self.assertEqual(diagnose(SSLError(endpoint_url='https://example.com',
                         error='CERTIFICATE_VERIFY_FAILED: self-signed certificate'))['error_category'], 'TLS_CERTIFICATE')
        self.assertEqual(diagnose(ReadTimeoutError(endpoint_url='https://example.com'))['error_category'], 'READ_TIMEOUT')

    def test_insecure_is_explicit_and_preserves_four_prompts(self):
        for insecure, expected in ((False, None), (True, False)):
            with patch('builtins.input', side_effect=['https://s3.example.com', '1']) as ordinary, \
                 patch('getpass.getpass', side_effect=['access', 'secret']) as hidden, \
                 patch('boto3.client') as factory, patch.object(Runner, 'execute', return_value=True), \
                 contextlib.redirect_stdout(io.StringIO()):
                self.assertTrue(interactive(insecure=insecure))
                self.assertIs(factory.call_args.kwargs['verify'], expected)
                self.assertEqual(ordinary.call_count + hidden.call_count, 4)


@unittest.skipUnless(shutil.which('openssl'), 'openssl required for local TLS integration')
class RealTLSIntegration(unittest.TestCase):
    def test_self_signed_default_fails_bypass_and_custom_ca_succeed(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                body = b'<ListAllMyBucketsResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/"><Owner><ID>test</ID></Owner><Buckets/></ListAllMyBucketsResult>'
                self.send_response(200)
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def log_message(self, *_):
                pass
        with tempfile.TemporaryDirectory() as tmp:
            cert, key = Path(tmp) / 'cert.pem', Path(tmp) / 'key.pem'
            subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                            '-subj', '/CN=localhost', '-addext', 'subjectAltName=DNS:localhost',
                            '-keyout', str(key), '-out', str(cert)], check=True, capture_output=True)
            server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(cert, key)
            server.socket = tls.wrap_socket(server.socket, server_side=True)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            def client(verify):
                return boto3.client('s3', endpoint_url=f'https://localhost:{server.server_port}',
                                    aws_access_key_id='test', aws_secret_access_key='test',
                                    region_name='us-east-1', verify=verify,
                                    config=Config(proxies={}, retries={'total_max_attempts': 1}))
            try:
                output = Path(tmp) / 'failure.jsonl'
                with contextlib.redirect_stdout(io.StringIO()) as stdout:
                    self.assertFalse(Runner(client(True), output).execute(1))
                self.assertIn('TLS_CERTIFICATE', stdout.getvalue())
                self.assertIn('--insecure', stdout.getvalue())
                saved = json.loads(output.read_text().splitlines()[0])
                self.assertEqual(saved['error_category'], 'TLS_CERTIFICATE')
                with warnings.catch_warnings():
                    warnings.simplefilter('ignore')
                    self.assertEqual(client(False).list_buckets()['ResponseMetadata']['HTTPStatusCode'], 200)
                self.assertEqual(client(str(cert)).list_buckets()['ResponseMetadata']['HTTPStatusCode'], 200)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)


if __name__ == '__main__':
    unittest.main()

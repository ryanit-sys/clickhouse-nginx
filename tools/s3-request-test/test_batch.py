import contextlib
import io
import json
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest.mock import patch
from urllib3.exceptions import InsecureRequestWarning
from auto_s3 import Runner, run_user
from batch_s3 import load_config, run_config


class BatchTests(unittest.TestCase):
    def config(self, folder):
        path = Path(folder) / 'users.json'
        data = dict(url='https://s3.example.com', insecure=True, error_requests=2, users=[
            dict(name='alice', access_key='access-a', private_key='secret-a'),
            dict(name='bob', access_key='access-b', private_key='secret-b', error_requests=3)])
        path.write_text(json.dumps(data))
        return path, data

    def test_multiple_users_separate_files_and_continue_after_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, _ = self.config(tmp)
            with patch('batch_s3.run_user', side_effect=[(False, {'attempted': 0}),
                      (True, {'attempted': 3, 'actual_http_errors': 3})]) as run, \
                 patch('builtins.input', side_effect=AssertionError('No input allowed')), \
                 contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertFalse(run_config(path, str(Path(tmp) / 'run.jsonl')))
            self.assertEqual(run.call_count, 2)
            self.assertEqual([c.kwargs['count'] for c in run.call_args_list], [2, 3])
            self.assertEqual(run.call_args_list[1].kwargs['output'].name, 'run-user-002.jsonl')
            self.assertEqual(output.getvalue().count('TLS certificate verification disabled for this run.'), 1)
            self.assertNotIn('secret-', output.getvalue())
            self.assertIn('bob', output.getvalue())

    def test_all_users_validated_before_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, data = self.config(tmp)
            data['users'][1]['error_requests'] = True
            path.write_text(json.dumps(data))
            with patch('batch_s3.run_user') as run:
                with self.assertRaises(ValueError):
                    run_config(path)
                run.assert_not_called()

    def test_validation_and_relative_ca(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, data = self.config(tmp)
            data['insecure'] = False
            data['ca_bundle'] = 'ca.pem'
            (Path(tmp) / 'ca.pem').touch()
            path.write_text(json.dumps(data))
            self.assertEqual(load_config(path)['ca_bundle'], str(Path(tmp) / 'ca.pem'))
            data['insecure'] = 'false'
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                load_config(path)

    def test_existing_output_prevents_all_requests(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, _ = self.config(tmp)
            (Path(tmp) / 'run-user-002.csv').touch()
            with patch('batch_s3.run_user') as run:
                with self.assertRaises(FileExistsError):
                    run_config(path, str(Path(tmp) / 'run.jsonl'))
                run.assert_not_called()

    def test_warning_filter_is_scoped_and_specific(self):
        def emit(_):
            warnings.warn('TLS warning 1', InsecureRequestWarning)
            warnings.warn('TLS warning 2', InsecureRequestWarning)
            warnings.warn('Other warning', UserWarning)
            return True
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always')
            with patch('boto3.client'), patch.object(Runner, 'execute', side_effect=emit), \
                 contextlib.redirect_stdout(io.StringIO()) as out:
                run_user('https://s3.example.com', 'key', 'secret', 2, insecure=True)
            self.assertEqual(len(caught), 1)
            self.assertIs(caught[0].category, UserWarning)
            self.assertEqual(out.getvalue().count('TLS certificate verification disabled for this run.'), 1)
            warnings.warn('Outside run', InsecureRequestWarning)
            self.assertEqual(len(caught), 2)
            with patch('boto3.client'), patch.object(Runner, 'execute', side_effect=emit), \
                 contextlib.redirect_stdout(io.StringIO()):
                run_user('https://s3.example.com', 'key', 'secret', 2, insecure=False)
            self.assertEqual(len(caught), 5)


if __name__ == '__main__':
    unittest.main()

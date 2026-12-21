import unittest
from test_s3 import audit

class AuditTests(unittest.TestCase):
    def test_mismatch_missing_duplicate_and_scope(self):
        m = dict(case='get',site='a',cluster='c',gateway='g',rid='r',status=200,
                 status_ok=True,expected_uid='alice')
        e = dict(site='a',cluster='c',gateway='g',rid='r',status=200,user_id='alice')
        self.assertTrue(audit([m],[e])[0]['passed'])
        for events in ([],[e,e],[dict(e,user_id='bob')],[dict(e,site='b')], [dict(e,status=500)]):
            self.assertFalse(audit([m],events)[0]['passed'])
        self.assertFalse(audit([dict(m,rid='')],[dict(e,rid='')])[0]['passed'])

if __name__ == '__main__':
    unittest.main()

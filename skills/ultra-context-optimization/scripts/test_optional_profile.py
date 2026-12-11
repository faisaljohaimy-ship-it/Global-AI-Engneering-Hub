import base64
import json
import unittest
from unittest.mock import patch
from optional_profile import quality_skill, receipt, configuration, mirror, lookup

REF = 'a' * 20
UID = '12345678-1234-4234-8234-123456789abc'
ROW = dict(workspace_id=UID, revision='a' * 40, engine='codex',
           outcome='passed', evidence_sha256='b' * 64)


def token(role='authenticated', anonymous=False):
    payload = base64.urlsafe_b64encode(json.dumps(dict(sub=UID, role=role, is_anonymous=anonymous)).encode()).decode().rstrip('=')
    return 'e30.' + payload + '.sig'


ENV = dict(F1_SUPABASE_APPROVED_REF=REF, F1_SUPABASE_PUBLISHABLE_KEY='sb_publishable_fixture',
           F1_SUPABASE_USER_JWT=token())


class Tests(unittest.TestCase):
    def test_quality_select_one(self):
        for host in ('codex', 'claude-code'):
            self.assertEqual(quality_skill(host, 'debug', ['systematic-debugging', 'test-driven-development']), 'systematic-debugging')

    def test_no_duplicate_or_missing_skill(self):
        self.assertIsNone(quality_skill('codex', 'debug'))
        self.assertIsNone(quality_skill('codex', 'debug', ['systematic-debugging'], already_covered=True))
        self.assertIsNone(quality_skill('codex', 'greeting', ['systematic-debugging']))

    def test_receipt_identity(self):
        self.assertEqual(receipt(ROW), receipt(dict(reversed(list(ROW.items())))))
        self.assertNotEqual(receipt(ROW)['receipt_id'], receipt(dict(ROW, engine='claude-code'))['receipt_id'])

    def test_receipt_no_free_text(self):
        for bad in (dict(ROW, prompt='private'), dict(ROW, revision='secret'), dict(ROW, workspace_id='not uuid'), dict(ROW, outcome='unknown')):
            with self.assertRaises((ValueError, TypeError)):
                receipt(bad)

    def test_disabled_or_wrong_project(self):
        with patch('optional_profile._request') as request:
            for ref, allowed in ((REF, False), ('b' * 20, True)):
                with self.assertRaises(ValueError): mirror(ROW, ref, allow_remote=allowed, env=ENV)
            request.assert_not_called()

    def test_privileged_keys_denied(self):
        for key, jwt in (('sb_secret_fixture', token()), ('sb_publishable_fixture', token('service_role')),
                         ('sb_publishable_fixture', token(anonymous=True))):
            with self.assertRaises(ValueError): configuration(REF, REF, key, jwt, allow_remote=True)

    def test_missing_or_non_boolean_anonymous_claim_is_rejected(self):
        for claims in (dict(sub=UID, role='authenticated'),
                       dict(sub=UID, role='authenticated', is_anonymous='false'),
                       dict(sub=UID, role='authenticated', is_anonymous=None)):
            payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip('=')
            with self.assertRaisesRegex(ValueError, 'authenticated user session required'):
                configuration(REF, REF, 'sb_publishable_fixture', 'e30.' + payload + '.sig',
                              allow_remote=True)

    def test_mirror_idempotent_readback(self):
        with patch('optional_profile._request', side_effect=[None, [receipt(ROW)]]) as request:
            result = mirror(ROW, REF, allow_remote=True, env=ENV)
            self.assertTrue(result['mirrored'] and result['local_authority'])
            self.assertEqual(request.call_count, 2)
            self.assertIn('ignore-duplicates', request.call_args_list[0].args[1]['Prefer'])
            self.assertIn('workspace_id=eq.', request.call_args_list[1].args[0])

    def test_mismatch_fails_closed(self):
        with patch('optional_profile._request', side_effect=[None, [receipt(dict(ROW, outcome='failed'))]]):
            with self.assertRaises(RuntimeError): mirror(ROW, REF, allow_remote=True, env=ENV)

    def test_network_failure_no_retry(self):
        with patch('optional_profile._request', side_effect=RuntimeError('unavailable')) as request:
            with self.assertRaises(RuntimeError): mirror(ROW, REF, allow_remote=True, env=ENV)
            self.assertEqual(request.call_count, 1)


    def test_lookup_same_workspace_and_revision(self):
        rows = [receipt(ROW), receipt(dict(ROW, engine='claude-code'))]
        with patch('optional_profile._request', return_value=rows) as request:
            self.assertEqual(lookup(UID, ROW['revision'], REF, allow_remote=True, env=ENV), rows)
            self.assertIn('revision=eq.' + ROW['revision'], request.call_args.args[0])
            self.assertIn('workspace_id=eq.' + UID, request.call_args.args[0])

    def test_lookup_rejects_other_scope_and_bad_digest(self):
        for row in [receipt(dict(ROW, revision='b' * 40)),
                    receipt(dict(ROW, workspace_id='12345678-1234-4234-8234-123456789abd')),
                    dict(receipt(ROW), receipt_id='0' * 64)]:
            with patch('optional_profile._request', return_value=[row]):
                with self.assertRaises(RuntimeError): lookup(UID, ROW['revision'], REF, allow_remote=True, env=ENV)

    def test_lookup_limits_and_no_network_by_default(self):
        with patch('optional_profile._request') as request:
            for limit in (0, 21, True):
                with self.assertRaises(ValueError): lookup(UID, ROW['revision'], REF, limit=limit, allow_remote=True, env=ENV)
            with self.assertRaises(ValueError): lookup(UID, ROW['revision'], REF, env=ENV)
            request.assert_not_called()


if __name__ == '__main__':
    unittest.main()

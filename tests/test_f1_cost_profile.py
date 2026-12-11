"""Offline policy and CLI tests; no SDK, provider, account or network required."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'skills/ultra-context-optimization/scripts/cost_profile.py'
spec = importlib.util.spec_from_file_location('cost_profile', SCRIPT)
profile = importlib.util.module_from_spec(spec)
spec.loader.exec_module(profile)
plan, compare = profile.plan, profile.compare
unique_object, reject_constant = profile.unique_object, profile.reject_constant


class ProfileTests(unittest.TestCase):
    def test_native_is_not_rerouted(self):
        for host in ('claude-code', 'codex'):
            p = plan(host, 'symbol', ['serena', 'litellm', 'batch-api'],
                     api_authorized=True, budget=100, maximum=1, deferred=True)
            self.assertEqual((p['context'], p['model_route'], p['dispatch']),
                             ('serena', 'native', 'interactive'))
            self.assertEqual(p['prompt_cache'], 'native-managed')

    def test_protected_and_reduced_are_unchanged(self):
        for kind, flags in [('protected', {}), ('short', {}), ('log', {'reduced': True}),
                            ('terminal', {'sensitive': True})]:
            p = plan('codex', kind, ['headroom', 'rtk', 'valkey'],
                     scoped_cache=True, experiment=True, **flags)
            self.assertEqual((p['context'], p['artifact_cache']), ('original', 'off'))

    def test_one_context_tool(self):
        ready = ['serena', 'context-mode', 'headroom', 'rtk']
        for kind, choice in [('symbol', 'serena'), ('indexed', 'context-mode'),
                             ('log', 'headroom'), ('tool-json', 'headroom'), ('terminal', 'headroom')]:
            self.assertEqual(plan('codex', kind, ready, experiment=True)['context'], choice)

    def test_rtk_opt_in_and_no_unverified_fallback(self):
        self.assertEqual(plan('claude-code', 'terminal', ['rtk'])['context'], 'original')
        self.assertEqual(plan('claude-code', 'terminal', ['rtk'], experiment=True)['context'], 'rtk')
        self.assertEqual(plan('codex', 'indexed')['context'], 'original')

    def test_api_fails_closed(self):
        for auth, budget, maximum, tools in [(False, 10, 1, ['litellm']), (True, 0, 1, ['litellm']),
            (True, True, 1, ['litellm']), (True, 10, 0, ['litellm']), (True, 10, 11, ['litellm']),
            (True, 10, None, ['litellm']), (True, 10, 1, [])]:
            p = plan('api', 'log', tools, api_authorized=auth, budget=budget, maximum=maximum)
            self.assertEqual((p['model_route'], p['dispatch']), ('blocked', 'blocked'))

    def test_batch_and_cache_require_authorization(self):
        p = plan('api', 'tool-json', ['litellm', 'batch-api', 'prompt-cache'],
                 api_authorized=True, budget=10, maximum=2, deferred=True)
        self.assertEqual((p['model_route'], p['dispatch'], p['prompt_cache']),
                         ('authorized-api', 'batch-candidate', 'provider-managed'))
        self.assertFalse(p['execution_performed'])
        self.assertFalse(p['authorization_verified'])

    def test_cache_and_telemetry_scope(self):
        p = plan('codex', 'log', ['valkey', 'langfuse'], scoped_cache=True, telemetry=True)
        self.assertEqual((p['artifact_cache'], p['telemetry']), ('scoped-valkey', 'private-metrics-only'))
        p = plan('codex', 'log', ['valkey', 'langfuse'], scoped_cache=True, telemetry=True, sensitive=True)
        self.assertEqual((p['artifact_cache'], p['telemetry']), ('off', 'local-only'))

    def test_sensitive_data_never_enables_new_api_route(self):
        p = plan('api', 'log', ['litellm', 'prompt-cache', 'batch-api'], sensitive=True,
                 api_authorized=True, budget=100, maximum=10, deferred=True)
        self.assertEqual((p['model_route'], p['dispatch'], p['prompt_cache']),
                         ('blocked', 'blocked', 'off'))

    def test_protected_kind_blocks_external_cost_paths_without_sensitive_flag(self):
        p = plan('api', 'protected', ['litellm', 'batch-api', 'prompt-cache', 'langfuse', 'valkey'],
                 api_authorized=True, budget=10, maximum=1, deferred=True,
                 telemetry=True, scoped_cache=True)
        self.assertEqual(
            (p['context'], p['model_route'], p['dispatch'], p['prompt_cache'],
             p['artifact_cache'], p['telemetry']),
            ('original', 'blocked', 'blocked', 'off', 'off', 'local-only'),
        )
        self.assertFalse(p['execution_performed'])

    def test_duplicate_and_nonfinite_json_rejected(self):
        with self.assertRaises(ValueError): unique_object([('host', 'api'), ('host', 'codex')])
        with self.assertRaises(ValueError): reject_constant('NaN')
        self.assertEqual(plan('api', 'log', ['litellm'], api_authorized=True,
                              budget=10**16, maximum=1)['model_route'], 'blocked')

    def test_invalid_inputs(self):
        for args in [('other', 'log', []), ('codex', 'unknown', []), ('codex', 'log', 'headroom'),
                     ('codex', 'log', ['other'])]:
            with self.assertRaises(ValueError): plan(*args)
        with self.assertRaises(ValueError): plan('codex', 'log', reduced=1)

    def records(self):
        a = dict(workload='fixture-a', host='api', provider='fixture', model='m', billing_scope='same',
                 quality_suite='q', quality_passed=True, receipt_verified=True, charged_microusd=100)
        return a, dict(a, charged_microusd=40)

    def test_measured_saving_and_regression(self):
        a, b = self.records()
        self.assertEqual(compare(a, b)['saving_percent'], 60)
        self.assertFalse(compare(b, a)['accept_lower_cost'])
        self.assertIsNone(compare(dict(a, charged_microusd=0), b)['saving_percent'])

    def test_comparison_rejects_unequal_or_unverified(self):
        a, b = self.records()
        for changes in [dict(model='other'), dict(billing_scope='other'), dict(quality_passed=False),
                        dict(receipt_verified=False), dict(charged_microusd=True), dict(charged_microusd=-1)]:
            with self.assertRaises(ValueError): compare(a, dict(b, **changes))

    def test_cli_native_and_blocked_api(self):
        for host, route in [('claude-code', 'native'), ('codex', 'native'), ('api', 'blocked')]:
            run = subprocess.run([sys.executable, '-I', '-B', str(SCRIPT), 'plan'],
                                 input=json.dumps(dict(host=host, kind='log', ready=['headroom'])),
                                 text=True, capture_output=True, timeout=5)
            self.assertEqual(run.returncode, 0, run.stderr)
            result = json.loads(run.stdout)
            self.assertEqual(result['model_route'], route)
            self.assertFalse(result['execution_performed'])

    def test_cli_invalid_input_fails_without_echo(self):
        for raw in ['{"host":"secret-value","host":"codex"}',
                    '{"host":"secret-value","kind":"log"}',
                    '{"host":"api","kind":"log","budget":NaN}',
                    'x' * 65537]:
            run = subprocess.run([sys.executable, '-I', '-B', str(SCRIPT), 'plan'],
                                 input=raw, text=True, capture_output=True, timeout=5)
            self.assertEqual(run.returncode, 2)
            self.assertEqual(run.stdout, '')
            self.assertEqual(run.stderr.strip(), 'invalid or unverified cost-profile input')


if __name__ == '__main__':
    unittest.main()

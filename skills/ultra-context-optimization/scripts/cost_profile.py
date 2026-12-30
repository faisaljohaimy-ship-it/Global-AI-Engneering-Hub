"""F1 cost-profile decisions: offline advice only, no execution or provider calls."""
import argparse
import json
import sys

HOSTS = ('claude-code', 'codex', 'api')
KINDS = ('protected', 'short', 'symbol', 'indexed', 'log', 'tool-json', 'terminal')
TOOLS = frozenset(('serena', 'context-mode', 'headroom', 'rtk', 'valkey',
                   'litellm', 'prompt-cache', 'batch-api', 'langfuse'))


def nonnegative(value):
    return type(value) is int and 0 <= value <= 10**15


def plan(host, kind, ready=(), *, reduced=False, sensitive=False, experiment=False,
         scoped_cache=False, telemetry=False, api_authorized=False, deferred=False,
         budget=None, maximum=None):
    """Select one existing context tool; ready means caller has reviewed host evidence."""
    if host not in HOSTS or kind not in KINDS:
        raise ValueError('unknown host or input kind')
    if not isinstance(ready, (list, tuple, set, frozenset)) or any(
            not isinstance(x, str) or x not in TOOLS for x in ready):
        raise ValueError('unknown capability')
    if any(type(x) is not bool for x in (reduced, sensitive, experiment, scoped_cache,
                                        telemetry, api_authorized, deferred)):
        raise ValueError('flags must be booleans')
    ready = set(ready)
    sensitive = sensitive or kind == 'protected'
    protected = sensitive or reduced or kind == 'short'
    context = 'original'
    if not protected:
        preferred = {'symbol': 'serena', 'indexed': 'context-mode', 'log': 'headroom',
                     'tool-json': 'headroom', 'terminal': 'headroom'}[kind]
        if preferred in ready:
            context = preferred
        elif kind == 'terminal' and experiment and 'rtk' in ready:
            context = 'rtk'
    native = host != 'api'
    funded = (api_authorized and not sensitive and nonnegative(budget) and nonnegative(maximum)
              and 0 < maximum <= budget and 'litellm' in ready)
    return {
        'host': host,
        'context': context,
        'preserve_original': True,
        'prompt_cache': 'native-managed' if native else (
            'provider-managed' if funded and 'prompt-cache' in ready else 'off'),
        'artifact_cache': 'scoped-valkey' if scoped_cache and not protected and 'valkey' in ready else 'off',
        'model_route': 'native' if native else ('authorized-api' if funded else 'blocked'),
        'dispatch': 'batch-candidate' if not native and funded and deferred and 'batch-api' in ready else (
            'blocked' if not native and not funded else 'interactive'),
        'telemetry': 'private-metrics-only' if telemetry and not sensitive and 'langfuse' in ready else 'local-only',
        'execution_performed': False,
        'authorization_verified': False,
    }


def compare(baseline, optimized):
    """Compare equal accepted workloads using integer micro-USD billing receipts."""
    keys = ('workload', 'host', 'provider', 'model', 'billing_scope', 'quality_suite')
    for record in (baseline, optimized):
        if not isinstance(record, dict) or any(not isinstance(record.get(k), str) or
                not record[k] for k in keys):
            raise ValueError('incomplete measurement identity')
        if record.get('quality_passed') is not True or record.get('receipt_verified') is not True:
            raise ValueError('quality and billing evidence required')
        if not nonnegative(record.get('charged_microusd')):
            raise ValueError('actual billed amount required')
    if any(baseline[k] != optimized[k] for k in keys):
        raise ValueError('workloads or billing conditions differ')
    old, new = baseline['charged_microusd'], optimized['charged_microusd']
    return {'baseline_microusd': old, 'optimized_microusd': new,
            'saved_microusd': old-new,
            'saving_percent': round((old-new)*100/old, 4) if old else None,
            'accept_lower_cost': new < old, 'receipt_authentication_performed': False}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate key')
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError('nonfinite number')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('plan', 'compare'))
    args = parser.parse_args()
    try:
        raw = sys.stdin.buffer.read(65537)
        if len(raw) > 65536:
            raise ValueError('input exceeds budget')
        data = json.loads(raw, object_pairs_hook=unique_object, parse_constant=reject_constant)
        if not isinstance(data, dict):
            raise ValueError('object required')
        result = plan(**data) if args.command == 'plan' else compare(**data)
        print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    except (ValueError, TypeError, UnicodeError, RecursionError):
        print('invalid or unverified cost-profile input', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())

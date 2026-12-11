"""Opt-in F1 quality selection and immutable Supabase receipt mirror."""
import base64
import hashlib
import json
import os
import re
import urllib.parse
import urllib.request
import uuid

SKILLS = {'debug': 'systematic-debugging', 'test': 'test-driven-development',
          'review': 'requesting-code-review', 'verify': 'verification-before-completion'}
ENGINES = ('codex', 'claude-code')
FIELDS = ('workspace_id', 'revision', 'engine', 'outcome', 'evidence_sha256')


def quality_skill(engine, intent, verified_skills=(), *, already_covered=False):
    if engine not in ENGINES or type(already_covered) is not bool:
        raise ValueError('invalid host or state')
    if not isinstance(verified_skills, (tuple, list, set, frozenset)):
        raise ValueError('verified skill list required')
    skill = SKILLS.get(intent)
    return skill if skill and skill in verified_skills and not already_covered else None


def hexstr(value, size):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{%d}' % size, value) is not None


def receipt(record):
    if not isinstance(record, dict) or set(record) != set(FIELDS):
        raise ValueError('receipt fields must be exact')
    if str(uuid.UUID(record['workspace_id'])) != record['workspace_id']:
        raise ValueError('canonical workspace UUID required')
    if (record['engine'] not in ENGINES or record['outcome'] not in ('passed', 'failed', 'blocked')
            or not hexstr(record['revision'], 40) or not hexstr(record['evidence_sha256'], 64)):
        raise ValueError('invalid receipt metadata')
    digest = hashlib.sha256(json.dumps(record, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return dict(record, receipt_id=digest)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def configuration(project_ref, approved_ref, publishable_key, token, *, allow_remote=False):
    if allow_remote is not True or project_ref != approved_ref or not re.fullmatch('[a-z0-9]{20}', project_ref):
        raise ValueError('remote mirror not authorized')
    if not re.fullmatch(r'sb_publishable_[A-Za-z0-9_-]+', publishable_key):
        raise ValueError('publishable key required')
    try:
        parts = token.split('.')
        if len(parts) != 3 or not all(re.fullmatch('[A-Za-z0-9_-]+', p) for p in parts):
            raise ValueError()
        claims = json.loads(base64.urlsafe_b64decode(parts[1] + '=' * (-len(parts[1]) % 4)))
        uuid.UUID(claims['sub'])
        if claims['role'] != 'authenticated' or claims.get('is_anonymous') is not False:
            raise ValueError()
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError('authenticated user session required') from None
    # This is a guard, not authentication. Supabase must validate the JWT and RLS.
    return ('https://' + project_ref + '.supabase.co/rest/v1/f1_handoff_receipts',
            {'apikey': publishable_key, 'Authorization': 'Bearer ' + token})


def _request(url, headers, data=None):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        request = urllib.request.Request(url, headers=headers, data=data, method='POST' if data is not None else 'GET')
        with opener.open(request, timeout=8) as response:
            content = response.read(65537)
        if len(content) > 65536:
            raise ValueError()
        return json.loads(content) if content else None
    except (OSError, ValueError, urllib.error.URLError):
        raise RuntimeError('Supabase mirror unavailable; retain local authoritative record') from None


def mirror(record, project_ref, *, allow_remote=False, env=None):
    """Explicit idempotent append + readback; no automatic sync, retries or local mutation."""
    row = receipt(record)
    env = os.environ if env is None else env
    url, headers = configuration(project_ref, env.get('F1_SUPABASE_APPROVED_REF', ''),
                                 env.get('F1_SUPABASE_PUBLISHABLE_KEY', ''),
                                 env.get('F1_SUPABASE_USER_JWT', ''), allow_remote=allow_remote)
    post_headers = dict(headers, **{'Content-Type': 'application/json',
                                    'Prefer': 'resolution=ignore-duplicates,return=minimal'})
    _request(url + '?on_conflict=owner_id,workspace_id,receipt_id', post_headers,
             json.dumps(row, separators=(',', ':')).encode())
    query = urllib.parse.urlencode({'select': ','.join(FIELDS + ('receipt_id',)),
                                   'workspace_id': 'eq.' + row['workspace_id'],
                                   'receipt_id': 'eq.' + row['receipt_id'], 'limit': '1'})
    stored = _request(url + '?' + query, headers)
    if stored != [row]:
        raise RuntimeError('Supabase receipt readback mismatch; retain local record')
    return {'mirrored': True, 'receipt_id': row['receipt_id'], 'local_authority': True}


def lookup(workspace_id, revision, project_ref, *, limit=10, allow_remote=False, env=None):
    """Read only a bounded same-workspace, same-revision set of verified envelopes."""
    if (str(uuid.UUID(workspace_id)) != workspace_id or not hexstr(revision, 40)
            or type(limit) is not int or not 1 <= limit <= 20):
        raise ValueError('invalid lookup scope')
    env = os.environ if env is None else env
    url, headers = configuration(project_ref, env.get('F1_SUPABASE_APPROVED_REF', ''),
                                 env.get('F1_SUPABASE_PUBLISHABLE_KEY', ''),
                                 env.get('F1_SUPABASE_USER_JWT', ''), allow_remote=allow_remote)
    query = urllib.parse.urlencode({'select': ','.join(FIELDS + ('receipt_id',)),
                                   'workspace_id': 'eq.' + workspace_id, 'revision': 'eq.' + revision,
                                   'limit': str(limit), 'order': 'created_at.desc,receipt_id.asc'})
    rows = _request(url + '?' + query, headers)
    try:
        if not isinstance(rows, list) or len(rows) > limit:
            raise ValueError()
        ids = set()
        for row in rows:
            if (not isinstance(row, dict) or set(row) != set(FIELDS + ('receipt_id',))
                    or row['workspace_id'] != workspace_id or row['revision'] != revision
                    or receipt({key: row[key] for key in FIELDS}) != row or row['receipt_id'] in ids):
                raise ValueError()
            ids.add(row['receipt_id'])
    except (ValueError, TypeError, AttributeError, KeyError):
        raise RuntimeError('invalid remote receipt; retain local authoritative record') from None
    return rows

"""Read-only engineering release provenance: reviewed main ancestry and exact CI runs."""
import argparse
import datetime
import json
import os
import pathlib
import re
import subprocess
import urllib.request

DEPENDENCY_AUDIT = '.github/workflows/dependency-audit.yml'
WORKFLOWS = {
    '.github/workflows/verify.yml': {'test', 'motion in Chromium'},
    '.github/workflows/operating-system.yml': {'operating system and motion unit tests', 'fresh Chromium and Motion Studio runtime evidence'},
    '.github/workflows/security.yml': {'Tracked secrets and Python execution hazards'},
    DEPENDENCY_AUDIT: {'Audit exact tracked npm locks'},
    '.github/workflows/motion-cross-browser.yml': {'Motion Studio in firefox', 'Motion Studio in webkit'},
    '.github/workflows/nextgen-intelligence.yml': {'Original camera motions in Chromium'},
    # Observed green on a GitHub-hosted runner at 6a0330a (run 46134437218, job 140946479217).
    '.github/workflows/isolation.yml': {'Full sandbox tier with no skipped isolation test'},
}
# Workflows that run on a push to main without gating a release, each mapped to the reason.
# tests/test_release_provenance.py requires every push-triggered workflow to be in WORKFLOWS or here.
NOT_RELEASE_GATING = {}
# The only tag shape release.yml accepts; docs/specs/gaie-20-layers/RELEASE_CHECKLIST.md quotes it.
TAG_PATTERN = r'engineering-os-v[0-9]+\.[0-9]+\.[0-9]+'


def _latest_successful_run(candidates, current, missing_error):
    if not candidates:
        raise ValueError(missing_error)
    executions = []
    for candidate in candidates:
        updated_at = datetime.datetime.fromisoformat(candidate['updated_at'].replace('Z', '+00:00'))
        if updated_at.utcoffset() != datetime.timedelta(0) or updated_at > current:
            raise ValueError('Invalid workflow execution timestamp')
        run_id = candidate.get('id')
        attempt = candidate.get('run_attempt')
        if type(run_id) is not int or run_id <= 0 or type(attempt) is not int or attempt <= 0:
            raise ValueError('Invalid workflow run identity')
        executions.append((updated_at, candidate))
    updated_at, run = max(executions, key=lambda item: (item[0], item[1]['run_attempt'], item[1]['id']))
    if run['status'] != 'completed' or run['conclusion'] != 'success':
        raise ValueError('Latest exact-commit workflow did not succeed')
    return updated_at, (run['id'], run['run_attempt'])


def _release_runs(document, commit, repository, now=None):
    current = now or datetime.datetime.now(datetime.timezone.utc)
    exact_runs = [
        run for run in document['workflow_runs']
        if run['path'] in WORKFLOWS and run['head_sha'] == commit and run['head_branch'] == 'main'
        and run['repository']['full_name'] == repository and run['head_repository']['full_name'] == repository
    ]
    push_runs = {}
    for path in WORKFLOWS:
        candidates = [run for run in exact_runs if run['path'] == path and run['event'] == 'push']
        _, push_runs[path] = _latest_successful_run(candidates, current, 'Missing required main push workflow')

    audits = [
        run for run in exact_runs if run['path'] == DEPENDENCY_AUDIT
        and run['event'] in {'push', 'schedule', 'workflow_dispatch'}
    ]
    updated_at, audit = _latest_successful_run(audits, current, 'Missing advisory audit')
    if current - updated_at > datetime.timedelta(hours=24):
        raise ValueError('A successful advisory audit within 24 hours is required')
    return push_runs, audit


def approved_runs(document, commit, repository, now=None):
    """Require all main push runs and return one workflow ID per path for existing callers."""
    runs, audit = _release_runs(document, commit, repository, now)
    runs[DEPENDENCY_AUDIT] = audit
    return {path: run_id for path, (run_id, _) in runs.items()}


def approved_jobs(document, path, run_id, commit, *, run_attempt=None):
    jobs=document['jobs']
    if document['total_count']!=len(jobs) or len(jobs)>100:raise ValueError('Incomplete job inventory')
    selected=[]
    for name in WORKFLOWS[path]:
        found=[r for r in jobs if r['name']==name]
        if len(found)!=1:raise ValueError('Missing or ambiguous required job')
        job=found[0]
        if job['run_id']!=run_id or job['head_sha']!=commit or job['status']!='completed' or job['conclusion']!='success':
            raise ValueError('Required job did not succeed at this exact run and commit')
        if run_attempt is not None:
            attempt = job.get('run_attempt')
            if type(attempt) is not int or attempt != run_attempt:
                raise ValueError('Required job belongs to another workflow attempt')
        selected.append({'name':name,'job_id':job['id']})
    return sorted(selected,key=lambda r:r['name'])


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        raise ValueError('Release API redirects refused')


def github_json(route, token):
    if not route.startswith('/repos/') or not token:raise ValueError('Explicit read-only API authorization required')
    request=urllib.request.Request('https://api.github.com'+route,headers={
        'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json','X-GitHub-Api-Version':'2022-11-28'})
    with urllib.request.build_opener(NoRedirect()).open(request,timeout=20) as response:
        raw=response.read(2*1024*1024+1)
    if len(raw)>2*1024*1024:raise ValueError('Oversized workflow metadata')
    return json.loads(raw)


def _verify_main_merge(commit):
    parents = subprocess.check_output(
        ['git', 'show', '-s', '--format=%P', commit], text=True, timeout=20,
    ).split()
    if len(parents) != 2:
        raise ValueError('Engineering release tag must point to a two-parent merge commit')
    subprocess.run(['git', 'merge-base', '--is-ancestor', commit, 'origin/main'], check=True, timeout=20)
    return parents[1]


def _merged_pull_request(document, repository, commit, candidate):
    if not isinstance(document, list):
        raise ValueError('Invalid pull request inventory')
    matched = []
    for entry in document:
        if not isinstance(entry, dict):
            continue
        if entry.get('merge_commit_sha') != commit or entry.get('state') != 'closed':
            continue
        merged_at, number = entry.get('merged_at'), entry.get('number')
        if not isinstance(merged_at, str) or not merged_at.strip() or type(number) is not int or number <= 0:
            continue
        base, head = entry.get('base'), entry.get('head')
        if not isinstance(base, dict) or not isinstance(head, dict):
            continue
        target = base.get('repo')
        if (not isinstance(target, dict) or target.get('full_name') != repository
                or base.get('ref') != 'main' or head.get('sha') != candidate):
            continue
        matched.append(entry)
    if len(matched) != 1:
        raise ValueError('Release commit must match one merged pull request into this repository main')
    number = matched[0]['number']
    return {
        'number': number,
        'url': f'https://github.com/{repository}/pull/{number}',
        'merged_at': matched[0]['merged_at'],
        'merge_commit_sha': commit,
        'head_sha': candidate,
    }


def _verified_workflow(repository, token, path, run, commit):
    run_id, run_attempt = run
    jobs = github_json(f'/repos/{repository}/actions/runs/{run_id}/attempts/{run_attempt}/jobs?per_page=100', token)
    return {
        'workflow': path,
        'run_id': run_id,
        'run_attempt': run_attempt,
        'url': f'https://github.com/{repository}/actions/runs/{run_id}',
        'jobs': approved_jobs(jobs, path, run_id, commit, run_attempt=run_attempt),
    }


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tag',required=True)
    parser.add_argument('--repository',required=True)
    parser.add_argument('--output',required=True,type=pathlib.Path)
    args=parser.parse_args()
    if not re.fullmatch(TAG_PATTERN,args.tag):raise ValueError('Invalid engineering tag')
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+',args.repository):raise ValueError('Invalid repository')
    commit=subprocess.check_output(['git','rev-parse','--verify',f'refs/tags/{args.tag}^{{commit}}'],text=True,timeout=20).strip()
    if not re.fullmatch('[a-f0-9]{40}',commit):raise ValueError('Invalid commit')
    candidate = _verify_main_merge(commit)
    token=os.environ.get('GH_TOKEN','')
    base=f'/repos/{args.repository}'
    pulls = github_json(f'{base}/commits/{commit}/pulls?per_page=100', token)
    pull_request = _merged_pull_request(pulls, args.repository, commit, candidate)
    run_document = github_json(f'{base}/actions/runs?head_sha={commit}&branch=main&per_page=100', token)
    runs, audit = _release_runs(run_document, commit, args.repository)
    verified = {path: _verified_workflow(args.repository, token, path, run, commit) for path, run in runs.items()}
    fresh_audit = verified[DEPENDENCY_AUDIT]
    if audit != runs[DEPENDENCY_AUDIT]:
        fresh_audit = _verified_workflow(args.repository, token, DEPENDENCY_AUDIT, audit, commit)
    result={'schema_version':1,'tag':args.tag,'commit':commit,'main_ancestor':True,
            'integration_pull_request':pull_request,
            'verified_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'workflows':list(verified.values()), 'fresh_dependency_audit':fresh_audit,
            'product_deployment_performed':False}
    with args.output.open('x') as output:json.dump(result,output,indent=2);output.write('\n')
    print(json.dumps({'tag':args.tag,'commit':commit,'required_workflows':len(verified)}))


if __name__=='__main__':main()

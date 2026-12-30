"""Authorize a review-first retry; dispatch only from a trusted workflow."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import quote

from select_checks import desktop_input, documentation


PREFIX = 'ci-review-first/'
SHA = re.compile(r'[0-9a-f]{40}')
WORKFLOW = '.github/workflows/ci.yml'
SIGNAL = '.github/workflows/review-first-signal.yml'
ADMISSION_JOB = 'checks / review-first'
STATIC_JOB = 'checks / static'
AGGREGATE = 'checks / checks'
STATUS_ACTOR = 'github-actions[bot]'
HEAVY_LANES = ('python', 'python-native', 'windows-cli', 'frontend', 'browser', 'desktop')
PYTHON_SHARDS = ('core', 'creation', 'agent-decisions', 'agent-cli', 'agent-core', 'media')
BROWSER_CASES = ('voice-fixture', 'assistant-fixtures-1', 'assistant-fixtures-2',
                 *(f'isolated, {shard}/6' for shard in range(1, 7)))
DESKTOP_JOBS = ('macos', 'windows', 'windows-arm64')


def workflow_path(run):
    return (run.get('path') or '').partition('@')[0]


def pilot(pr):
    return pr['base']['ref'] == 'main' and pr['head']['ref'].casefold().startswith(PREFIX)


def verdict(review, head):
    if review.get('commit_id') != head:
        return None
    state = review.get('state', '').upper()
    if state not in {'COMMENTED', 'APPROVED', 'CHANGES_REQUESTED'} or not review.get('submitted_at'):
        return None
    if state == 'CHANGES_REQUESTED':
        return 'block'
    first = (review.get('body') or '').strip().splitlines()
    if first and first[0] == f'PRECHECK PASS {head}':
        return 'pass'
    if first and first[0] in {f'PRECHECK WITHHOLD {head}', f'PRECHECK REQUEST CHANGES {head}'}:
        return 'block'
    if state == 'APPROVED':
        return 'clear'
    return None


def api(path):
    return json.loads(subprocess.check_output(
        ['gh', 'api', path], text=True, timeout=30,
    ))


def pages(path, key=None, *, read=api):
    separator = '&' if '?' in path else '?'
    for number in range(1, 11):
        page = read(f'{path}{separator}per_page=100&page={number}')
        items = page[key] if key else page
        yield from items
        if len(items) < 100:
            return
    raise ValueError('API pagination limit exceeded; no admission')


def matching_run(run, pr):
    return (workflow_path(run) == WORKFLOW and run.get('event') == 'pull_request'
            and run.get('head_sha') == pr['head']['sha'] and run.get('head_branch') == pr['head']['ref']
            and (run.get('head_repository') or {}).get('id') == pr['head']['repo']['id'])


def eligible_runs(repo, pr, prefix, *, read=api):
    candidate = pr['merge_commit_sha']
    name = f'review-first-{prefix}-{pr["number"]}-{candidate}'
    path = f'repos/{repo}/actions/artifacts?name={quote(name, safe="")}'
    for artifact in pages(path, 'artifacts', read=read):
        if artifact.get('name') != name or artifact.get('expired'):
            continue
        run_id = artifact['workflow_run']['id']
        run = read(f'repos/{repo}/actions/runs/{run_id}')
        if matching_run(run, pr):
            yield run


def live_candidate(pr, head, merge_sha, *, include_drafts=False):
    return (pilot(pr) and pr.get('state') == 'open' and (include_drafts or not pr.get('draft'))
            and type((pr['head'].get('repo') or {}).get('id')) is int
            and pr['head']['repo']['id'] > 0
            and SHA.fullmatch(head or '') is not None
            and SHA.fullmatch(merge_sha or '') is not None
            and pr['head']['sha'] == head and pr.get('merge_commit_sha') == merge_sha)


def review_authorized(repo, pr, *, read=api):
    head, number = pr['head']['sha'], pr['number']
    latest = {}
    submitted = sorted(pages(f'repos/{repo}/pulls/{number}/reviews', read=read),
                       key=lambda review: (review.get('submitted_at') or '', int(review['id'])))
    for review in submitted:
        login = review['user']['login'].casefold()
        if login == pr['user']['login'].casefold():
            continue
        if review.get('author_association') not in {'OWNER', 'MEMBER', 'COLLABORATOR'}:
            continue
        decision = verdict(review, head)
        if not decision:
            continue
        if decision != 'clear' or latest.get(login) != 'pass':
            latest[login] = decision
    authorized = []
    for login, decision in latest.items():
        if decision == 'clear':
            continue
        permission = read(f'repos/{repo}/collaborators/{quote(login, safe="")}/permission')
        if permission.get('permission') in {'write', 'maintain', 'admin'}:
            authorized.append(decision)
    return 'pass' in authorized and 'block' not in authorized


def attempt_jobs(repo, run_id, attempt, *, read=api):
    return list(pages(f'repos/{repo}/actions/runs/{run_id}/attempts/{attempt}/jobs',
                      'jobs', read=read))


def unique_job(jobs, name):
    matches = [job for job in jobs if job.get('name') == name]
    return matches[0] if len(matches) == 1 else None


def static_success(jobs):
    return (unique_job(jobs, STATIC_JOB) or {}).get('conclusion') == 'success'


def admit(event, repo, merge_sha, run_id, attempt, *, read=api):
    """Read-only admission on an explicit retry of the original PR workflow."""
    if attempt < 2:
        return False, 'initial PR event runs static only'
    pr_event = event['pull_request']
    pr = read(f'repos/{repo}/pulls/{int(pr_event["number"])}')
    if (not live_candidate(pr, pr_event['head']['sha'], merge_sha)
            or source_key(pr) != source_key(pr_event)):
        return False, 'live PR or merge candidate changed, closed, or draft'
    if not review_authorized(repo, pr, read=read):
        return False, 'no current independent PRECHECK PASS, or unresolved block'
    run = read(f'repos/{repo}/actions/runs/{run_id}')
    if (run.get('id') != run_id or run.get('run_attempt') != attempt
            or not matching_run(run, pr)):
        return False, 'retry does not belong to this exact Release run and source'
    for prior in range(attempt - 1, 0, -1):
        if static_success(attempt_jobs(repo, run_id, prior, read=read)):
            return True, 'review and previous static attempt verified'
    return False, 'no successful previous static job'


def source_key(pr):
    source = pr['head']['repo']['id']
    return hashlib.sha256(json.dumps([source, pr['head']['ref'], pr['head']['sha']]).encode('utf-8')).hexdigest()


def dispatch_candidates(event, repo, *, include_drafts=False, read=api):
    signal = event['workflow_run']
    head = signal.get('head_sha', '')
    kind = (workflow_path(signal), signal.get('event'))
    if (kind not in {(SIGNAL, 'pull_request_review'), (WORKFLOW, 'pull_request')}
            or not SHA.fullmatch(head or '')):
        return [], 'not a pilot wake'
    head_repo = signal.get('head_repository') or {}
    owner = (head_repo.get('owner') or {}).get('login')
    branch = signal.get('head_branch')
    source = head_repo.get('id')
    upstream = (event.get('repository') or {}).get('id')
    if (not owner or not isinstance(branch, str) or not branch.casefold().startswith(PREFIX)
            or type(source) is not int or source <= 0 or type(upstream) is not int or upstream <= 0):
        return [], 'missing source repository or branch identity'

    use_live_sources = kind == (SIGNAL, 'pull_request_review') and source == upstream
    path = f'repos/{repo}/pulls?state=open&base=main'
    if not use_live_sources:
        path += f'&head={quote(f"{owner}:{branch}", safe="")}'
    matches = []
    for pr in pages(path, read=read):
        actual_source = (pr['head'].get('repo') or {}).get('id')
        if (live_candidate(pr, head, pr.get('merge_commit_sha'), include_drafts=include_drafts)
                and pr['head']['ref'] == branch
                and type(actual_source) is int and actual_source > 0
                and (use_live_sources or actual_source == source)):
            matches.append(pr)
    if len(matches) > 256:
        return [], 'too many matching pilot PRs; no admission'
    return matches, 'resolved live pilot candidates' if matches else 'no current pilot PR'


def identity_matrix(event, repo, *, read=api):
    matches, reason = dispatch_candidates(event, repo, read=read)
    return [{'number': pr['number'], 'key': source_key(pr)} for pr in matches], reason


def dispatch_target(event, repo, *, number=None, key=None, pending_enabled=False, read=api):
    """Revalidate one live PR and select only its waiting admission job."""
    matches, reason = dispatch_candidates(event, repo, read=read)
    if not matches:
        return None, reason
    if number is not None or key is not None:
        matches = [pr for pr in matches if pr['number'] == number and source_key(pr) == key]
    if len(matches) != 1:
        return None, 'no unique current pilot PR for this identity'
    pr = matches[0]
    head = pr['head']['sha']
    if not review_authorized(repo, pr, read=read):
        return None, 'waiting for eligible current PRECHECK PASS'
    if any(eligible_runs(repo, pr, 'started', read=read)):
        return None, 'this candidate already admitted; use existing run for retry'
    runs = list(eligible_runs(repo, pr, 'static', read=read))
    if len(runs) != 1:
        return None, 'no unique original static run'
    run = runs[0]
    if run.get('run_attempt') != 1:
        return None, 'automatic retry already attempted; manual retry only'
    waiting_result = run.get('conclusion')
    if run.get('status') != 'completed' or waiting_result not in {'failure', 'success'}:
        return None, 'original static-only run has not finished waiting'
    if waiting_result == 'success' and (not pending_enabled or not waiting_status(repo, pr, run['id'], read=read)):
        return None, 'successful static-only run lacks the required pending status'
    jobs = attempt_jobs(repo, int(run['id']), int(run['run_attempt']), read=read)
    if not static_success(jobs):
        return None, 'static did not pass on latest attempt'
    admission = unique_job(jobs, ADMISSION_JOB)
    if (not admission or admission.get('conclusion') != waiting_result
            or admission.get('run_id') != run['id'] or admission.get('run_attempt') != 1
            or type(admission.get('id')) is not int or admission['id'] <= 0):
        return None, 'expected waiting admission job is missing'
    aggregate = unique_job(jobs, AGGREGATE)
    if (aggregate or {}).get('conclusion') != waiting_result:
        return None, 'expected blocked aggregate is missing'
    if not heavy_skipped(jobs):
        return None, 'original run is not a static-only attempt'
    current = read(f'repos/{repo}/pulls/{pr["number"]}')
    if not live_candidate(current, head, pr['merge_commit_sha']) or source_key(current) != source_key(pr):
        return None, 'candidate changed before retry'
    return (int(run['id']), admission['id']), 'review and static-only original run verified'


def run_url(repo, run_id):
    return f'https://github.com/{repo}/actions/runs/{run_id}'


def waiting_description(merge_sha, run_id):
    return f'Waiting for PRECHECK PASS | {merge_sha} | run {run_id}'


def waiting_status(repo, pr, run_id, *, read=api):
    statuses = pages(f'repos/{repo}/commits/{pr["head"]["sha"]}/statuses', read=read)
    entry = next((item for item in statuses
                  if str(item.get('context') or '').casefold() == AGGREGATE.casefold()), {})
    return bool(entry and entry.get('state') == 'pending'
                and (entry.get('creator') or {}).get('login') == STATUS_ACTOR
                and entry.get('description') == waiting_description(pr['merge_commit_sha'], run_id)
                and entry.get('target_url') == run_url(repo, run_id))


def initial_wait(event, repo, merge_sha, run_id, *, read=api):
    original = event['pull_request']
    pr = read(f'repos/{repo}/pulls/{int(original["number"])}')
    return (live_candidate(pr, original['head']['sha'], merge_sha, include_drafts=True)
            and source_key(pr) == source_key(original) and waiting_status(repo, pr, run_id, read=read))


def heavy_skipped(jobs):
    return all((unique_job(jobs, f'checks / {lane}') or {}).get('conclusion') == 'skipped'
               for lane in HEAVY_LANES)


def heavy_success(jobs, *, desktop_required):
    required = [*(f'checks / python ({shard})' for shard in PYTHON_SHARDS),
                'checks / python-native', 'checks / windows-cli', 'checks / frontend',
                *(f'checks / browser ({case})' for case in BROWSER_CASES)]
    if desktop_required:
        required.extend(f'checks / desktop / {job}' for job in DESKTOP_JOBS)
    elif (unique_job(jobs, 'checks / desktop') or {}).get('conclusion') != 'skipped':
        return False
    return all((unique_job(jobs, name) or {}).get('conclusion') == 'success' for name in required)


def tree_leaves(repo, tree_sha, *, read=api):
    tree = read(f'repos/{repo}/git/trees/{tree_sha}?recursive=1')
    if tree.get('sha') != tree_sha or tree.get('truncated') is not False:
        raise ValueError('Incomplete tree')
    entries = tree['tree']
    if not isinstance(entries, list):
        raise ValueError('Missing tree entries')
    leaves, seen = {}, set()
    for entry in entries:
        path, mode, kind, sha = (entry[key] for key in ('path', 'mode', 'type', 'sha'))
        if (not isinstance(path, str) or path in seen or '\\' in path or '\0' in path
                or any(part in {'', '.', '..'} for part in path.split('/'))
                or not SHA.fullmatch(sha)):
            raise ValueError('Invalid tree entry')
        seen.add(path)
        if (kind, mode) == ('tree', '040000'):
            continue
        if (kind, mode) not in {('blob', '100644'), ('blob', '100755'), ('blob', '120000'),
                                ('commit', '160000')}:
            raise ValueError('Unknown tree entry')
        leaves[path] = (mode, kind, sha)
    return leaves


def trusted_main_sha(repo, *, read=api):
    try:
        ref = read(f'repos/{repo}/git/ref/heads/main')
        target = ref['object']
        sha = target['sha']
        if ref['ref'] == 'refs/heads/main' and target['type'] == 'commit' and SHA.fullmatch(sha):
            return sha
    except (AttributeError, KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError):
        pass
    return None


def candidate_changed_paths(repo, pr, base, *, read=api):
    try:
        head, merge = pr['head']['sha'], pr['merge_commit_sha']
        if not all(SHA.fullmatch(sha or '') for sha in (base, head, merge)):
            return None
        candidate = read(f'repos/{repo}/git/commits/{merge}')
        if (candidate.get('sha') != merge
                or [parent['sha'] for parent in candidate['parents']] != [base, head]):
            return None
        original = read(f'repos/{repo}/git/commits/{base}')
        if original.get('sha') != base:
            return None
        before_sha, after_sha = original['tree']['sha'], candidate['tree']['sha']
        if not all(SHA.fullmatch(sha) for sha in (before_sha, after_sha)):
            return None
        before = tree_leaves(repo, before_sha, read=read)
        after = tree_leaves(repo, after_sha, read=read)
        return {path for path in before.keys() | after.keys() if before.get(path) != after.get(path)}
    except (AttributeError, KeyError, TypeError, ValueError, OSError, subprocess.SubprocessError):
        return None


def status_result(repo, pr, run, *, base_sha=None, read=api):
    run_id, attempt = run['id'], run['run_attempt']
    pending = ('pending', waiting_description(pr['merge_commit_sha'], run_id))
    if run['status'] == 'in_progress':
        return pending if attempt == 1 else ('pending', 'Full Release checks running')
    if run['status'] != 'completed':
        return None
    jobs = attempt_jobs(repo, run_id, attempt, read=read)
    admission = (unique_job(jobs, ADMISSION_JOB) or {}).get('conclusion')
    aggregate = (unique_job(jobs, AGGREGATE) or {}).get('conclusion')
    if (attempt == 1 and static_success(jobs) and heavy_skipped(jobs)
            and admission == aggregate and admission in {'success', 'failure'}):
        return pending
    if run['conclusion'] != 'success' or aggregate != 'success':
        return 'failure', 'Release checks failed or did not complete'
    static_runs = list(eligible_runs(repo, pr, 'static', read=read))
    if len(static_runs) != 1 or static_runs[0]['id'] != run_id:
        return 'pending', 'Exact merge candidate static evidence unavailable'
    for prior in range(attempt - 1, 0, -1):
        previous = attempt_jobs(repo, run_id, prior, read=read)
        names = {job['name'] for job in jobs}
        jobs.extend(job for job in previous if job['name'] not in names)
    if not static_success(jobs):
        return 'pending', 'Successful static check unavailable'
    admission = (unique_job(jobs, ADMISSION_JOB) or {}).get('conclusion')
    paths = candidate_changed_paths(repo, pr, base_sha, read=read)
    if paths is None:
        return 'pending', 'Exact candidate change scope unavailable'
    if paths and all(documentation(path) for path in paths):
        if admission == 'skipped' and heavy_skipped(jobs):
            return 'success', 'Documentation-only Release checks passed'
        return 'pending', 'Documentation-only check evidence unavailable'
    desktop_required = not paths or any(desktop_input(path) for path in paths)
    if (attempt < 2 or admission != 'success' or not heavy_success(jobs, desktop_required=desktop_required)
            or not any(item['id'] == run_id for item in eligible_runs(repo, pr, 'started', read=read))):
        return 'pending', 'Full checks or admission evidence unavailable'
    return 'success', 'Full Release checks passed'


def pending_protocol(repo, pr, *, read=api):
    file = read(f'repos/{repo}/contents/{WORKFLOW}?ref={pr["merge_commit_sha"]}')
    return (file.get('encoding') == 'base64'
            and b'review-first-pending-status:' in base64.b64decode(file['content']))


def status_target(event, repo, *, read=api):
    signal = event['workflow_run']
    if (workflow_path(signal), signal.get('event')) != (WORKFLOW, 'pull_request'):
        return None
    matches, _ = dispatch_candidates(event, repo, include_drafts=True, read=read)
    if len(matches) != 1:
        return None
    pr = matches[0]
    if not pending_protocol(repo, pr, read=read):
        return None
    head, merge_sha = pr['head']['sha'], pr['merge_commit_sha']
    if any(other['number'] != pr['number'] and other['head']['sha'] == head
           for other in pages(f'repos/{repo}/pulls?state=open&base=main', read=read)):
        return None
    run_id = signal['id']
    run_path = f'repos/{repo}/actions/runs/{run_id}'
    run = read(run_path)
    if (not matching_run(run, pr) or run['id'] != run_id or run['status'] != signal['status']
            or run['run_attempt'] != signal['run_attempt']):
        return None
    runs = pages(f'repos/{repo}/actions/workflows/ci.yml/runs?head_sha={head}&event=pull_request',
                 'workflow_runs', read=read)
    if max((item['id'] for item in runs if matching_run(item, pr)), default=0) != run_id:
        return None
    base_sha = (trusted_main_sha(repo, read=read)
                if run['status'] == 'completed' and run['conclusion'] == 'success' else None)
    result = status_result(repo, pr, run, base_sha=base_sha, read=read)
    current = read(f'repos/{repo}/pulls/{pr["number"]}')
    latest = read(run_path)
    if (not result or not live_candidate(current, head, merge_sha, include_drafts=True)
            or source_key(current) != source_key(pr) or latest['status'] != run['status']
            or latest['run_attempt'] != run['run_attempt']):
        return None
    state, description = result
    if state == 'success' and trusted_main_sha(repo, read=read) != base_sha:
        return None
    return head, state, description, run_url(repo, run_id)


def set_status(repo, target):
    head, state, description, url = target
    subprocess.run(['gh', 'api', '--method', 'POST', f'repos/{repo}/statuses/{head}',
                    '-f', f'context={AGGREGATE}', '-f', f'state={state}',
                    '-f', f'description={description}', '-f', f'target_url={url}'], check=True, timeout=30)


def admission_output(admitted, waiting):
    with Path(os.environ['GITHUB_OUTPUT']).open('a', encoding='utf-8') as output:
        output.write(f'admitted={str(admitted).lower()}\nwaiting={str(waiting).lower()}\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['admit', 'identify', 'dispatch', 'publish-status'])
    mode = parser.parse_args().mode
    event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text(encoding='utf-8'))
    repo = os.environ['GITHUB_REPOSITORY']
    if mode == 'identify':
        matrix, reason = identity_matrix(event, repo)
        print(reason)
        with Path(os.environ['GITHUB_OUTPUT']).open('a', encoding='utf-8') as output:
            output.write(f"ready={str(bool(matrix)).lower()}\n")
            output.write(f"matrix={json.dumps({'include': matrix}, separators=(',', ':'))}\n")
        return
    if mode == 'publish-status':
        attempts = 6 if event['workflow_run']['status'] == 'in_progress' else 1
        for retry in range(attempts):
            target = status_target(event, repo)
            if target:
                set_status(repo, target)
                return
            if retry + 1 < attempts:
                time.sleep(5)
        return
    pending_enabled = os.environ.get('REVIEW_FIRST_PENDING_STATUS') == 'true'
    if mode == 'dispatch':
        target, reason = dispatch_target(event, repo, number=int(os.environ['REVIEW_FIRST_PR']),
                                         key=os.environ['REVIEW_FIRST_KEY'], pending_enabled=pending_enabled)
        print(reason)
        if target:
            run_id, job_id = target
            subprocess.run(['gh', 'api', '--method', 'POST',
                            f'repos/{repo}/actions/jobs/{job_id}/rerun'],
                           check=True, timeout=30)
            print(f'requested admission job {job_id} and downstream checks in original Release run {run_id}')
        return
    merge_sha = os.environ['GITHUB_SHA']
    run_id, attempt = int(os.environ['GITHUB_RUN_ID']), int(os.environ['GITHUB_RUN_ATTEMPT'])
    if pending_enabled and attempt == 1:
        for retry in range(6):
            if initial_wait(event, repo, merge_sha, run_id):
                admission_output(False, True)
                print('Static checks passed; required commit status is waiting for PRECHECK PASS.')
                return
            if retry < 5:
                time.sleep(5)
    admitted, reason = admit(event, repo, merge_sha, run_id, attempt)
    print(reason)
    if not admitted:
        raise SystemExit(reason)
    admission_output(True, False)
    Path('review-first-started.txt').write_text(os.environ['GITHUB_SHA'] + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()

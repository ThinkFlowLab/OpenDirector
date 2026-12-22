"""Admit one review-first Release checks run for a current tested PR candidate.

The pilot is advisory, not a security boundary or merge authorization.
All API reads use the fork-safe, read-only workflow token.
"""
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import quote


PREFIX = 'ci-review-first/'
SHA = re.compile(r'[0-9a-f]{40}')
WORKFLOW = '.github/workflows/ci.yml'


def pilot(pr):
    return pr['base']['ref'].casefold() == 'main' and pr['head']['ref'].casefold().startswith(PREFIX)


def verdict(review, head):
    if review.get('commit_id') != head:
        return None
    state = review.get('state', '').upper()
    if state not in {'COMMENTED', 'APPROVED', 'CHANGES_REQUESTED'} or not review.get('submitted_at'):
        return None
    if state == 'CHANGES_REQUESTED':
        return 'block'
    first = (review.get('body') or '').strip().splitlines()
    if not first:
        return None
    if first[0] == f'PRECHECK PASS {head}' and state in {'COMMENTED', 'APPROVED'}:
        return 'pass'
    if first[0] in {f'PRECHECK WITHHOLD {head}', f'PRECHECK REQUEST CHANGES {head}'}:
        return 'block'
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


def eligible_runs(repo, name, event, head, *, read=api):
    path = f'repos/{repo}/actions/artifacts?name={quote(name, safe="")}'
    for artifact in pages(path, 'artifacts', read=read):
        if artifact.get('name') != name or artifact.get('expired'):
            continue
        run_id = artifact['workflow_run']['id']
        run = read(f'repos/{repo}/actions/runs/{run_id}')
        if (run.get('path') == WORKFLOW and run.get('event') == event
                and run.get('head_sha') == head):
            yield run


def decide(event, repo, merge_sha, run_id, *, read=api):
    """Return (admitted, reason). Never admit stale/missing evidence."""
    submitted = event.get('review', {})
    pr_event = event['pull_request']
    head = pr_event['head']['sha']
    if not SHA.fullmatch(head) or not SHA.fullmatch(merge_sha) or not pilot(pr_event):
        return False, 'not a pilot candidate'
    if event.get('action') != 'submitted':
        return False, 'not a newly submitted review'
    number = int(pr_event['number'])
    pr = read(f'repos/{repo}/pulls/{number}')
    if (not pilot(pr) or pr.get('state') != 'open' or pr.get('draft')
            or pr['head']['sha'] != head or pr.get('merge_commit_sha') != merge_sha):
        return False, 'PR or merge candidate changed, closed, or draft'
    review = read(f'repos/{repo}/pulls/{number}/reviews/{int(submitted["id"])}')
    if verdict(review, head) != 'pass':
        return False, 'no explicit current PRECHECK PASS'
    login = review['user']['login']
    if login != submitted['user']['login'] or login.casefold() == pr['user']['login'].casefold():
        return False, 'author or mismatched reviewer'
    permission = read(f'repos/{repo}/collaborators/{quote(login, safe="")}/permission')
    if permission.get('permission') not in {'write', 'maintain', 'admin'}:
        return False, 'reviewer lacks repository write authority'
    latest = {}
    for other in pages(f'repos/{repo}/pulls/{number}/reviews', read=read):
        if (other['user']['login'].casefold() != login.casefold()
                and other.get('author_association') not in {'OWNER', 'MEMBER', 'COLLABORATOR'}):
            continue
        value = verdict(other, head)
        if value:
            key = other['user']['login'].casefold()
            order = (other['submitted_at'], int(other['id']))
            if key not in latest or order > latest[key][0]:
                latest[key] = (order, value)
    if latest.get(login.casefold()) != ((review['submitted_at'], int(review['id'])), 'pass'):
        return False, 'review has been superseded'
    for reviewer, (_, value) in latest.items():
        if value != 'block' or reviewer == pr['user']['login'].casefold():
            continue
        permission = read(f'repos/{repo}/collaborators/{quote(reviewer, safe="")}/permission')
        if permission.get('permission') in {'write', 'maintain', 'admin'}:
            return False, 'current independent review requests changes or withholds'
    static_runs = eligible_runs(repo, f'review-first-static-{number}-{merge_sha}',
                                'pull_request', head, read=read)
    for run in static_runs:
        jobs = pages(f'repos/{repo}/actions/runs/{run["id"]}/jobs', 'jobs', read=read)
        if any(job.get('name') == 'checks / static' and
               job.get('conclusion') == 'success' for job in jobs):
            break
    else:
        return False, 'static check on this candidate has not succeeded yet'
    started = eligible_runs(repo, f'review-first-started-{number}-{merge_sha}',
                            'pull_request_review', head, read=read)
    if any(int(run['id']) != run_id for run in started):
        return False, 'full checks already admitted for this candidate; rerun the existing run if needed'
    return True, 'current independent PRECHECK PASS and static evidence verified'


def main():
    event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text(encoding='utf-8'))
    admitted, reason = decide(event, os.environ['GITHUB_REPOSITORY'],
                              os.environ['GITHUB_SHA'], int(os.environ['GITHUB_RUN_ID']))
    print(reason)
    with Path(os.environ['GITHUB_OUTPUT']).open('a', encoding='utf-8') as output:
        output.write(f'admitted={str(admitted).lower()}\n')
    if admitted:
        Path('review-first-started.txt').write_text(os.environ['GITHUB_SHA'] + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()

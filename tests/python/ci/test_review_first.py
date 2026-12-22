"""Review-first admission, including failure and duplicate evidence paths."""
import copy
import importlib.util
from pathlib import Path

import pytest
import yaml


pytestmark = [pytest.mark.cpu, pytest.mark.ready]
ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location('review_first', ROOT / 'scripts/ci/review_first.py')
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
HEAD, MERGE = 'a' * 40, 'b' * 40
REPO = 'example/project'
PR = {
    'number': 17, 'base': {'ref': 'main'},
    'head': {'ref': 'ci-review-first/example', 'sha': HEAD},
    'user': {'login': 'author'}, 'state': 'open', 'draft': False,
    'merge_commit_sha': MERGE,
}
REVIEW = {
    'id': 42, 'body': f'PRECHECK PASS {HEAD}\nReviewed implementation.',
    'commit_id': HEAD, 'state': 'COMMENTED', 'submitted_at': '2026-12-22T11:00:00Z',
    'user': {'login': 'reviewer'}, 'author_association': 'COLLABORATOR',
}


@pytest.fixture
def case():
    pr, review = copy.deepcopy(PR), copy.deepcopy(REVIEW)
    event = {'action': 'submitted', 'pull_request': copy.deepcopy(pr), 'review': copy.deepcopy(review)}
    root = f'repos/{REPO}'
    routes = {
        f'{root}/pulls/17': pr,
        f'{root}/pulls/17/reviews/42': review,
        f'{root}/collaborators/reviewer/permission': {'permission': 'write'},
        f'{root}/pulls/17/reviews?per_page=100&page=1': [review],
        f'{root}/actions/artifacts?name=review-first-static-17-{MERGE}&per_page=100&page=1': {
            'artifacts': [{'name': f'review-first-static-17-{MERGE}', 'expired': False,
                           'workflow_run': {'id': 100}}],
        },
        f'{root}/actions/runs/100': {
            'id': 100, 'path': gate.WORKFLOW, 'event': 'pull_request', 'head_sha': HEAD,
        },
        f'{root}/actions/runs/100/jobs?per_page=100&page=1': {
            'jobs': [{'name': 'checks / static', 'conclusion': 'success'}],
        },
        f'{root}/actions/artifacts?name=review-first-started-17-{MERGE}&per_page=100&page=1': {'artifacts': []},
    }
    return event, routes, pr, review


def decide(case):
    event, routes, _, _ = case
    return gate.decide(event, REPO, MERGE, 200, read=routes.__getitem__)[0]


def test_current_independent_precheck_and_static_success_admit(case):
    assert decide(case)


@pytest.mark.parametrize('body,state', [
    ('PASS ' + HEAD, 'COMMENTED'),
    ('PRECHECK PASS ' + 'f' * 40, 'COMMENTED'),
    ('PRECHECK PASS ' + HEAD[:7], 'COMMENTED'),
    ('WITHHOLD\nPRECHECK PASS ' + HEAD, 'COMMENTED'),
    ('PRECHECK PASS ' + HEAD, 'DISMISSED'),
    ('PRECHECK PASS ' + HEAD, 'CHANGES_REQUESTED'),
])
def test_reject_other_verdicts(case, body, state):
    _, _, _, review = case
    review.update(body=body, state=state)
    assert not decide(case)


@pytest.mark.parametrize('change', [
    {'state': 'closed'}, {'draft': True}, {'merge_commit_sha': 'c' * 40},
    {'head': {'ref': PR['head']['ref'], 'sha': 'd' * 40}},
    {'head': {'ref': 'normal', 'sha': HEAD}},
])
def test_live_candidate_must_still_match(case, change):
    _, _, pr, _ = case
    pr.update(change)
    assert not decide(case)


def test_author_and_unqualified_reviewer_cannot_admit(case):
    _, routes, pr, _ = case
    pr['user']['login'] = 'reviewer'
    assert not decide(case)
    pr['user']['login'] = 'author'
    routes[f'repos/{REPO}/collaborators/reviewer/permission']['permission'] = 'read'
    assert not decide(case)


def test_early_static_or_failed_static_does_not_admit(case):
    _, routes, _, _ = case
    jobs = routes[f'repos/{REPO}/actions/runs/100/jobs?per_page=100&page=1']['jobs']
    jobs[0]['conclusion'] = None
    assert not decide(case)
    jobs[0]['conclusion'] = 'failure'
    assert not decide(case)


def test_wrong_workflow_or_expired_static_does_not_admit(case):
    _, routes, _, _ = case
    run = routes[f'repos/{REPO}/actions/runs/100']
    run['path'] = '.github/workflows/other.yml'
    assert not decide(case)
    run['path'] = gate.WORKFLOW
    routes[f'repos/{REPO}/actions/artifacts?name=review-first-static-17-{MERGE}&per_page=100&page=1']['artifacts'][0]['expired'] = True
    assert not decide(case)


def test_duplicate_precheck_does_not_admit_new_run_but_current_rerun_can(case):
    _, routes, _, _ = case
    name = f'review-first-started-17-{MERGE}'
    artifact = {'name': name, 'expired': False, 'workflow_run': {'id': 201}}
    routes[f'repos/{REPO}/actions/artifacts?name={name}&per_page=100&page=1']['artifacts'] = [artifact]
    run = {'id': 201, 'path': gate.WORKFLOW, 'event': 'pull_request_review', 'head_sha': HEAD}
    routes[f'repos/{REPO}/actions/runs/201'] = run
    assert not decide(case)
    artifact['workflow_run']['id'] = 200
    routes[f'repos/{REPO}/actions/runs/200'] = {**run, 'id': 200}
    assert decide(case)


def test_later_withhold_and_foreign_block(case):
    _, routes, _, _ = case
    reviews = routes[f'repos/{REPO}/pulls/17/reviews?per_page=100&page=1']
    later = copy.deepcopy(REVIEW)
    later.update(id=43, body=f'PRECHECK WITHHOLD {HEAD}', submitted_at='2026-12-22T11:01:00Z')
    reviews.append(later)
    assert not decide(case)
    later.update(user={'login': 'stranger'}, author_association='NONE')
    assert decide(case)
    later.update(user={'login': 'other'}, author_association='COLLABORATOR')
    routes[f'repos/{REPO}/collaborators/other/permission'] = {'permission': 'write'}
    assert not decide(case)


def test_workflow_keeps_regular_and_privilege_boundary():
    workflow = yaml.safe_load((ROOT / '.github/workflows/ci.yml').read_text(encoding='utf-8'))
    assert workflow[True]['pull_request_review'] == {'types': ['submitted']}
    assert 'pull_request_target' not in workflow[True]
    assert workflow[True]['push'] == {'branches': ['main']}
    assert workflow[True]['merge_group'] == {'types': ['checks_requested'], 'branches': ['main']}
    jobs = workflow['jobs']
    assert jobs['review-first']['permissions'] == {
        'contents': 'read', 'actions': 'read', 'pull-requests': 'read'}
    assert jobs['checks']['permissions'] == {'contents': 'read'}
    assert 'needs.review-first.outputs.admitted' in jobs['checks']['if']
    assert 'ci-review-first/' in jobs['checks']['with']['review-first-wait']
    assert jobs['checks']['uses'] == './.github/workflows/release-checks.yml'


def test_submission_time_not_review_creation_id_determines_latest(case):
    _, routes, _, _ = case
    reviews = routes[f'repos/{REPO}/pulls/17/reviews?per_page=100&page=1']
    later = {**REVIEW, 'id': 40, 'body': f'PRECHECK WITHHOLD {HEAD}',
             'submitted_at': '2026-12-22T11:01:00Z'}
    reviews.append(later)
    assert not decide(case)
    later['state'] = 'DISMISSED'
    assert decide(case)
    later['state'] = 'PENDING'
    assert decide(case)

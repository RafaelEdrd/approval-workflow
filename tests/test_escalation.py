"""Exercise deadline handling without a background scheduler or wall-clock sleeps."""
from datetime import datetime, timedelta, timezone

import approval_workflow.approval as routing
from approval_workflow.auth import verify_token
from .conftest import SECRET
from .test_api import create


def test_overdue_review_requires_admin_and_distinct_eligible_reviewer(env, monkeypatch):
    client, users = env
    old_now = datetime.now(timezone.utc) - timedelta(days=10)
    real_now = routing.utc_now
    monkeypatch.setattr(routing, 'utc_now', lambda: old_now)
    record = create(client, users['requester'], amount_cents=100000)
    route = f"/requests/{record['id']}"
    assert client.post(route + '/submit', json={'version': 1}, headers=users['requester']).status_code == 200
    monkeypatch.setattr(routing, 'utc_now', real_now)
    assert client.get('/reviews/overdue', headers=users['requester']).status_code == 403
    pending = client.get('/reviews/overdue', headers=users['admin'])
    assert pending.status_code == 200
    assert pending.json()[0]['request_id'] == record['id']
    delegate_id = verify_token(users['approver2']['Authorization'][7:], SECRET)
    request = {'version': 2, 'assignee_id': delegate_id, 'reason': 'Current reviewer is unavailable'}
    assert client.post(route + '/escalate', json=request, headers=users['requester']).status_code == 403
    escalation = client.post(route + '/escalate', json=request, headers=users['admin'])
    assert escalation.status_code == 200, escalation.text
    assert escalation.json()['version'] == 3
    assert client.get('/reviews/overdue', headers=users['admin']).json() == []
    history = client.get(route + '/history', headers=users['requester']).json()
    assert history[-1]['action'] == 'escalate'
    assert history[-1]['details']['to'] == delegate_id
    assert client.post(route + '/review', json={
        'version': 3, 'decision': 'approve', 'note': 'Validated cost and delivery'
    }, headers=users['approver2']).status_code == 200


def test_escalation_not_allowed_before_due_or_with_invalid_reason(env):
    client, users = env
    record = create(client, users['requester'])
    route = f"/requests/{record['id']}"
    client.post(route + '/submit', json={'version': 1}, headers=users['requester'])
    delegate_id = verify_token(users['approver2']['Authorization'][7:], SECRET)
    response = client.post(route + '/escalate', json={
        'version': 2, 'assignee_id': delegate_id, 'reason': 'A valid reason for reassignment'
    }, headers=users['admin'])
    assert response.status_code == 409
    assert client.post(route + '/escalate', json={
        'version': 2, 'assignee_id': delegate_id, 'reason': '  short  '
    }, headers=users['admin']).status_code == 422

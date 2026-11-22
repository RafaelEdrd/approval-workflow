from approval_workflow.auth import verify_token
from .test_api import create
from .conftest import SECRET


def user_id(headers):
    return verify_token(headers['Authorization'][7:], SECRET)


def test_high_value_requires_independent_approvers(env):
    client, users = env
    record = create(client, users['requester'], amount_cents=500000)
    path = f"/requests/{record['id']}"
    assert client.post(path + '/submit', json={'version': 1}, headers=users['requester']).status_code == 200
    route = client.get(path + '/steps', headers=users['requester']).json()
    assert [(step['role'], step['state']) for step in route] == [
        ('approver', 'PENDING'), ('admin', 'WAITING')]
    first = client.post(path + '/review', json={'version': 2, 'decision': 'approve',
                        'note': 'Reviewed technical proposal'}, headers=users['approver'])
    assert first.status_code == 200, first.text
    assert first.json()['status'] == 'SUBMITTED'
    assert client.post(path + '/review', json={'version': 3, 'decision': 'approve',
                       'note': 'Not an authorized second reviewer'}, headers=users['approver']).status_code == 403
    approved = client.post(path + '/review', json={'version': 3, 'decision': 'approve',
                           'note': 'Budget reviewed and approved'}, headers=users['admin'])
    assert approved.status_code == 200, approved.text
    assert approved.json()['status'] == 'APPROVED'
    assert [step['state'] for step in client.get(path + '/steps', headers=users['requester']).json()] == [
        'APPROVED', 'APPROVED']


def test_delegation_is_versioned_and_restricted(env):
    client, users = env
    record = create(client, users['requester'], amount_cents=150000)
    path = f"/requests/{record['id']}"
    client.post(path + '/submit', json={'version': 1}, headers=users['requester'])
    other_id = user_id(users['approver2'])
    assert client.post(path + '/delegate', json={'version': 2, 'assignee_id': other_id},
                       headers=users['requester']).status_code == 403
    delegated = client.post(path + '/delegate', json={'version': 2, 'assignee_id': other_id},
                            headers=users['admin'])
    assert delegated.status_code == 200
    assert delegated.json()['version'] == 3
    assert client.post(path + '/delegate', json={'version': 2, 'assignee_id': other_id},
                       headers=users['admin']).status_code == 409
    body = {'version': 3, 'decision': 'approve', 'note': 'Checks completed'}
    assert client.post(path + '/review', json=body, headers=users['approver']).status_code == 403
    assert client.post(path + '/review', json=body, headers=users['approver2']).status_code == 200


def test_resubmission_rebuilds_route_when_amount_changes(env):
    client, users = env
    record = create(client, users['requester'], amount_cents=100000)
    path = f"/requests/{record['id']}"
    client.post(path + '/submit', json={'version': 1}, headers=users['requester'])
    returned = client.post(path + '/review', json={'version': 2, 'decision': 'request_changes',
                          'note': 'Adjust the total amount'}, headers=users['approver'])
    assert returned.status_code == 200
    updated = client.put(path, json={'version': 3, 'title': 'Replacement display',
                         'amount_cents': 800000, 'justification': 'Additional accessories are required'},
                         headers=users['requester'])
    assert updated.status_code == 200
    sent = client.post(path + '/submit', json={'version': 4}, headers=users['requester'])
    assert sent.status_code == 200
    assert sent.json()['review_cycle'] == 2
    steps = client.get(path + '/steps', headers=users['requester']).json()
    assert [s['role'] for s in steps] == ['approver', 'admin']

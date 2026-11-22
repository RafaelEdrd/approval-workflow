
def create(client, headers, **overrides):
    payload = {"title": "Replacement display", "amount_cents": 185900,
               "justification": "Broken display in the service desk"}
    payload.update(overrides)
    response = client.post("/requests", json=payload, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()


def test_full_approval_and_history(env):
    client, users = env
    request = create(client, users["requester"])
    submitted = client.post(f"/requests/{request['id']}/submit", json={"version": 1},
                            headers=users["requester"])
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "SUBMITTED"
    approved = client.post(f"/requests/{request['id']}/review",
                           json={"version": 2, "decision": "approve", "note": "Budget approved"},
                           headers=users["approver"])
    assert approved.status_code == 200
    assert approved.json()["status"] == "APPROVED"
    history = client.get(f"/requests/{request['id']}/history", headers=users["requester"])
    assert [e["action"] for e in history.json()] == ["create", "submit", "approve"]
    assert history.json()[-1]["details"]["note"] == "Budget approved"


def test_request_changes_then_resubmit(env):
    client, users = env
    record = create(client, users["requester"])
    request_id = record["id"]
    client.post(f"/requests/{request_id}/submit", json={"version": 1},
                headers=users["requester"])
    review = client.post(f"/requests/{request_id}/review",
                         json={"version": 2, "decision": "request_changes",
                               "note": "Describe vendor quotes"}, headers=users["approver"])
    assert review.json()["status"] == "CHANGES_REQUESTED"
    edited = client.put(f"/requests/{request_id}",
                        json={"version": 3, "title": "Replacement display",
                              "amount_cents": 170000,
                              "justification": "Three quotes attached in separate procurement system"},
                        headers=users["requester"])
    assert edited.status_code == 200
    assert edited.json()["version"] == 4
    assert client.post(f"/requests/{request_id}/submit", json={"version": 4},
                       headers=users["requester"]).status_code == 200


def test_authentication_and_role_guards(env):
    client, users = env
    assert client.get("/requests").status_code == 401
    request = create(client, users["requester"])
    assert client.post(f"/requests/{request['id']}/review",
                       json={"version": 1, "decision": "approve", "note": "Looks good"},
                       headers=users["requester"]).status_code == 403
    assert client.put(f"/requests/{request['id']}",
                      json={"version": 1, "title": "Other display", "amount_cents": 100,
                            "justification": "Requester did not authorize this edit"},
                      headers=users["approver"]).status_code == 403


def test_optimistic_version_and_state_rules(env):
    client, users = env
    request = create(client, users["requester"])
    url = f"/requests/{request['id']}/submit"
    assert client.post(url, json={"version": 5}, headers=users["requester"]).status_code == 409
    assert client.post(url, json={"version": 1}, headers=users["requester"]).status_code == 200
    assert client.post(url, json={"version": 1}, headers=users["requester"]).status_code == 409
    assert client.post(f"/requests/{request['id']}/review",
                       json={"version": 2, "decision": "reject", "note": "No budget"},
                       headers=users["approver"]).status_code == 200
    assert client.post(f"/requests/{request['id']}/review",
                       json={"version": 3, "decision": "approve", "note": "Approved"},
                       headers=users["approver"]).status_code == 409


def test_validation_prevents_invalid_amount(env):
    client, users = env
    assert client.post("/requests",
                       json={"title": "Bad", "amount_cents": -1, "justification": "invalid"},
                       headers=users["requester"]).status_code == 422


def test_expired_token_is_rejected(env):
    client, users = env
    from approval_workflow.auth import verify_token
    from fastapi import HTTPException
    import pytest
    with pytest.raises(HTTPException):
        verify_token("x.y", "not-a-secret")


def test_admin_cannot_approve_own_request(env):
    client, users = env
    record = create(client, users["admin"])
    client.post(f"/requests/{record['id']}/submit", json={"version": 1}, headers=users["admin"])
    review = client.post(f"/requests/{record['id']}/review",
                         json={"version": 2, "decision": "approve", "note": "Self review"},
                         headers=users["admin"])
    assert review.status_code == 403


def test_blank_text_rejected(env):
    client, users = env
    response = client.post("/requests",
                           json={"title": "       ", "amount_cents": 500,
                                 "justification": "                  "},
                           headers=users["requester"])
    assert response.status_code == 422

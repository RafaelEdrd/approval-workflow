import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from approval_workflow.api import create_app
from approval_workflow.auth import issue_token
from approval_workflow.models import ApprovalRule, Base, User

SECRET = "tests-have-a-long-and-nonproduction-secret-12345"


@pytest.fixture
def env():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as db:
        users = {}
        for role in ("requester", "approver", "admin"):
            user = User(name=role, email=f"{role}@example.test", role=role)
            db.add(user)
            db.flush()
            users[role] = user.id
        extra = User(name="Secondary Approver", email="approver2@example.test", role="approver")
        db.add(extra)
        db.flush()
        users["approver2"] = extra.id
        # Low value uses one reviewer; high value uses two independent decisions.
        for low, high, order, role in [
            (1, 250000, 1, "approver"),
            (250001, 1000000000, 1, "approver"),
            (250001, 1000000000, 2, "admin"),
        ]:
            db.add(ApprovalRule(min_cents=low, max_cents=high, sequence=order, role=role))
        db.commit()
    app = create_app(factory, secret=SECRET)
    with TestClient(app) as client:
        yield client, {role: {"Authorization": f"Bearer {issue_token(uid, SECRET)}"}
                       for role, uid in users.items()}
    engine.dispose()

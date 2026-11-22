"""Local demo bootstrap. Never run automatically at application startup."""
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from approval_workflow.models import ApprovalRule, User  # noqa: E402


def main():
    engine = create_engine(os.getenv("DATABASE_URL", "sqlite:///./approval-workflow.db"))
    with Session(engine) as db:
        for email, name, role in [
            ("requester@example.test", "Demo Requester", "requester"),
            ("approver@example.test", "Demo Approver", "approver"),
            ("admin@example.test", "Demo Admin", "admin"),
        ]:
            if db.scalar(select(User).where(User.email == email)) is None:
                db.add(User(name=name, email=email, role=role))
        if not db.scalar(select(ApprovalRule.id)):
            for low, high, sequence, role in [
                (1, 250000, 1, "approver"),
                (250001, 1000000000, 1, "approver"),
                (250001, 1000000000, 2, "admin"),
            ]:
                db.add(ApprovalRule(min_cents=low, max_cents=high, sequence=sequence, role=role))
        db.commit()
    print("Local demo users created. Use issue_token.py to issue test credentials.")


if __name__ == "__main__":
    main()

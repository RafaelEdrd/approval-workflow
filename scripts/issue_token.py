"""Issue a demo token for an existing local user; requires APP_SECRET."""
import argparse
import os
import sys
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from approval_workflow.auth import issue_token  # noqa: E402
from approval_workflow.models import User  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("email", help="Email of existing demo user")
    args = parser.parse_args()
    secret = os.getenv("APP_SECRET", "")
    if len(secret) < 32:
        raise SystemExit("APP_SECRET must contain at least 32 characters")
    engine = create_engine(os.getenv("DATABASE_URL", "sqlite:///./approval-workflow.db"))
    with Session(engine) as db:
        user = db.scalar(select(User).where(User.email == args.email))
        if user is None:
            raise SystemExit("User not found")
        print(issue_token(user.id, secret))


if __name__ == "__main__":
    main()

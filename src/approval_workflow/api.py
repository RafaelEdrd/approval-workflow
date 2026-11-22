
import os
from collections.abc import Iterator
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from .auth import verify_token
from .approval import delegate, escalate, overdue, review, steps, submit
from .models import AuditEvent, PurchaseRequest, User, utc_now
from .service import accessible_record, audit, list_visible


class NewRequest(BaseModel):
    title: str = Field(min_length=4, max_length=140)
    amount_cents: int = Field(ge=1, le=1_000_000_000)
    justification: str = Field(min_length=10, max_length=2000)

    @field_validator("title", "justification")
    @classmethod
    def nonblank(cls, value: str, info) -> str:
        normalized = value.strip()
        minimum = 4 if info.field_name == "title" else 10
        if len(normalized) < minimum:
            raise ValueError("Text is too short after trimming")
        return normalized


class UpdateRequest(NewRequest):
    version: int = Field(ge=1)


class VersionedAction(BaseModel):
    version: int = Field(ge=1)


class ReviewAction(VersionedAction):
    decision: Literal["approve", "reject", "request_changes"]
    note: str = Field(min_length=5, max_length=500)

    @field_validator("note")
    @classmethod
    def nonblank_note(cls, value: str) -> str:
        normalized = value.strip()
        if len(normalized) < 5:
            raise ValueError("Note is too short after trimming")
        return normalized


class DelegateAction(VersionedAction):
    assignee_id: str = Field(min_length=32, max_length=32)


class EscalateAction(DelegateAction):
    reason: str = Field(min_length=10, max_length=500)

    @field_validator("reason")
    @classmethod
    def nonblank_reason(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 10:
            raise ValueError("Reason is too short after trimming")
        return cleaned


class RequestView(BaseModel):
    id: str
    requester_id: str
    title: str
    amount_cents: int
    justification: str
    status: str
    version: int
    reviewed_by: str | None
    review_cycle: int

    model_config = {"from_attributes": True}


def create_app(
    session_factory: sessionmaker[Session] | None = None,
    *,
    secret: str | None = None,
) -> FastAPI:
    secret = secret if secret is not None else os.getenv("APP_SECRET", "")
    if len(secret) < 32:
        raise RuntimeError("Set APP_SECRET to a random value of at least 32 characters")

    if session_factory is None:
        url = os.getenv("DATABASE_URL", "sqlite:///./approval-workflow.db")
        engine = create_engine(url, pool_pre_ping=True)
        session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    app = FastAPI(title="Approval Workflow", version="1.1.0")

    def get_db() -> Iterator[Session]:
        with session_factory() as db:
            yield db

    Db = Annotated[Session, Depends(get_db)]

    def current_user(db: Db, authorization: Annotated[str | None, Header()] = None) -> User:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Bearer token required")
        user_id = verify_token(authorization[7:], secret)
        user = db.get(User, user_id)
        if user is None or not user.active:
            raise HTTPException(status_code=401, detail="Invalid access token")
        return user

    Actor = Annotated[User, Depends(current_user)]

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/reviews/overdue")
    def list_overdue(db: Db, actor: Actor):
        if actor.role != "admin":
            raise HTTPException(status_code=403, detail="Administrator role required")
        return [{"request_id": request.id, "cycle": step.cycle,
                 "step": step.sequence, "role": step.role,
                 "due_at": step.due_at.isoformat(),
                 "delegated_to": step.delegated_to}
                for step, request in overdue(db)]

    @app.get("/requests", response_model=list[RequestView])
    def list_requests(db: Db, actor: Actor):
        return list_visible(db, actor)

    @app.post("/requests", status_code=201, response_model=RequestView)
    def create_request(data: NewRequest, db: Db, actor: Actor):
        record = PurchaseRequest(
            requester_id=actor.id,
            title=data.title.strip(),
            amount_cents=data.amount_cents,
            justification=data.justification.strip(),
            status="DRAFT",
        )
        db.add(record)
        db.flush()
        audit(db, record, actor, "create", None)
        db.commit()
        db.refresh(record)
        return record

    @app.get("/requests/{request_id}", response_model=RequestView)
    def get_request(request_id: str, db: Db, actor: Actor):
        return accessible_record(db, actor, request_id)

    @app.put("/requests/{request_id}", response_model=RequestView)
    def update_request(request_id: str, data: UpdateRequest, db: Db, actor: Actor):
        record = accessible_record(db, actor, request_id)
        if record.requester_id != actor.id:
            raise HTTPException(status_code=403, detail="Only the requester can edit")
        if record.status not in ("DRAFT", "CHANGES_REQUESTED"):
            raise HTTPException(status_code=409, detail="Request cannot be edited in this state")
        if record.version != data.version:
            raise HTTPException(status_code=409, detail="Stale request version")
        # Editing is also an optimistic state change; values and version update atomically.
        from sqlalchemy import update as sql_update
        result = db.execute(
            sql_update(PurchaseRequest)
            .where(PurchaseRequest.id == request_id, PurchaseRequest.version == data.version)
            .values(title=data.title.strip(), amount_cents=data.amount_cents,
                    justification=data.justification.strip(), version=data.version + 1,
                    updated_at=utc_now())
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            db.rollback()
            raise HTTPException(status_code=409, detail="Concurrent change detected")
        db.refresh(record)
        audit(db, record, actor, "edit", record.status)
        db.commit()
        db.refresh(record)
        return record

    @app.post("/requests/{request_id}/submit", response_model=RequestView)
    def submit_request(request_id: str, data: VersionedAction, db: Db, actor: Actor):
        record = accessible_record(db, actor, request_id)
        if record.requester_id != actor.id:
            raise HTTPException(status_code=403, detail="Only requester can submit")
        if record.status not in ("DRAFT", "CHANGES_REQUESTED"):
            raise HTTPException(status_code=409, detail="Cannot submit in this state")
        return submit(db, record, actor, data.version)

    @app.post("/requests/{request_id}/review", response_model=RequestView)
    def review_request(request_id: str, data: ReviewAction, db: Db, actor: Actor):
        if actor.role not in ("approver", "admin"):
            raise HTTPException(status_code=403, detail="Approver role required")
        record = accessible_record(db, actor, request_id)
        if record.requester_id == actor.id:
            raise HTTPException(status_code=403, detail="Self-approval is not allowed")
        if record.status != "SUBMITTED":
            raise HTTPException(status_code=409, detail="Request is not awaiting review")
        return review(db, record, actor, version=data.version,
                      decision=data.decision, note=data.note.strip())

    @app.get("/requests/{request_id}/steps")
    def approval_steps(request_id: str, db: Db, actor: Actor):
        record = accessible_record(db, actor, request_id)
        return [{"cycle": step.cycle, "sequence": step.sequence, "role": step.role,
                 "state": step.state, "delegated_to": step.delegated_to,
                 "decided_by": step.decided_by,
                 "due_at": step.due_at.isoformat() if step.due_at else None}
                for step in steps(db, record)]

    @app.post("/requests/{request_id}/delegate", response_model=RequestView)
    def delegate_review(request_id: str, data: DelegateAction, db: Db, actor: Actor):
        if actor.role != "admin":
            raise HTTPException(status_code=403, detail="Administrator role required")
        record = accessible_record(db, actor, request_id)
        if record.status != "SUBMITTED":
            raise HTTPException(status_code=409, detail="Request is not awaiting review")
        assignee = db.get(User, data.assignee_id)
        if assignee is None:
            raise HTTPException(status_code=422, detail="Unknown delegate")
        return delegate(db, record, actor, version=data.version, assignee=assignee)

    @app.post("/requests/{request_id}/escalate", response_model=RequestView)
    def escalate_review(request_id: str, data: EscalateAction, db: Db, actor: Actor):
        if actor.role != "admin":
            raise HTTPException(status_code=403, detail="Administrator role required")
        record = accessible_record(db, actor, request_id)
        assignee = db.get(User, data.assignee_id)
        if assignee is None:
            raise HTTPException(status_code=422, detail="Unknown assignee")
        return escalate(db, record, actor, version=data.version, assignee=assignee,
                        reason=data.reason)

    @app.get("/requests/{request_id}/history")
    def history(request_id: str, db: Db, actor: Actor):
        accessible_record(db, actor, request_id)
        events = db.scalars(select(AuditEvent).where(AuditEvent.request_id == request_id)
                            .order_by(AuditEvent.id)).all()
        return [{"action": e.action, "previous_status": e.previous_status,
                 "current_status": e.current_status, "actor_id": e.actor_id,
                 "details": e.details, "occurred_at": e.occurred_at.isoformat()} for e in events]

    return app

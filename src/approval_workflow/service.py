from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .models import AuditEvent, PurchaseRequest, User, utc_now

REVIEW_DECISIONS = {
    "approve": "APPROVED",
    "reject": "REJECTED",
    "request_changes": "CHANGES_REQUESTED",
}


def visible_to(actor: User, record: PurchaseRequest) -> bool:
    return actor.role in ("approver", "admin") or record.requester_id == actor.id


def accessible_record(db: Session, actor: User, request_id: str) -> PurchaseRequest:
    record = db.get(PurchaseRequest, request_id)
    if record is None or not visible_to(actor, record):
        raise HTTPException(status_code=404, detail="Request not found")
    return record


def audit(
    db: Session,
    record: PurchaseRequest,
    actor: User,
    action: str,
    previous: str | None,
    details: dict | None = None,
) -> None:
    db.add(AuditEvent(
        request_id=record.id,
        actor_id=actor.id,
        action=action,
        previous_status=previous,
        current_status=record.status,
        details=details or {},
    ))


def change_state(
    db: Session,
    record: PurchaseRequest,
    actor: User,
    action: str,
    next_state: str,
    expected_version: int,
    *,
    details: dict | None = None,
) -> PurchaseRequest:
    if record.version != expected_version:
        raise HTTPException(status_code=409, detail="Stale request version")
    previous = record.status
    result = db.execute(
        update(PurchaseRequest)
        .where(PurchaseRequest.id == record.id, PurchaseRequest.version == expected_version)
        .values(status=next_state, version=expected_version + 1, updated_at=utc_now(),
                reviewed_by=actor.id if action in REVIEW_DECISIONS else record.reviewed_by)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="Concurrent change detected")
    db.refresh(record)
    audit(db, record, actor, action, previous, details)
    db.commit()
    db.refresh(record)
    return record


def list_visible(db: Session, actor: User) -> list[PurchaseRequest]:
    query = select(PurchaseRequest).order_by(PurchaseRequest.created_at.desc(), PurchaseRequest.id)
    if actor.role == "requester":
        query = query.where(PurchaseRequest.requester_id == actor.id)
    return list(db.scalars(query).all())

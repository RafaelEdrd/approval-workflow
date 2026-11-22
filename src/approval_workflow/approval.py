"""Approval routing and decisions. All state transitions are transactional."""
from __future__ import annotations

from datetime import timedelta, timezone
from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .models import ApprovalRule, ApprovalStep, PurchaseRequest, User, utc_now
from .service import audit

STEP_SLA = timedelta(hours=72)


def route_for(db: Session, amount_cents: int) -> list[ApprovalRule]:
    rules = list(db.scalars(select(ApprovalRule)
        .where(ApprovalRule.min_cents <= amount_cents, ApprovalRule.max_cents >= amount_cents)
        .order_by(ApprovalRule.sequence)).all())
    if not rules or [rule.sequence for rule in rules] != list(range(1, len(rules) + 1)):
        raise HTTPException(status_code=409, detail="No unambiguous approval route configured")
    if len({(rule.min_cents, rule.max_cents) for rule in rules}) != 1:
        raise HTTPException(status_code=409, detail="Overlapping approval routes")
    return rules


def _cas(db: Session, record: PurchaseRequest, expected: int, **fields) -> None:
    result = db.execute(update(PurchaseRequest).where(
        PurchaseRequest.id == record.id, PurchaseRequest.version == expected
    ).values(version=expected + 1, updated_at=utc_now(), **fields)
        .execution_options(synchronize_session=False))
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="Concurrent change detected")
    db.refresh(record)


def submit(db: Session, record: PurchaseRequest, actor: User, version: int) -> PurchaseRequest:
    if record.version != version:
        raise HTTPException(status_code=409, detail="Stale request version")
    rules = route_for(db, record.amount_cents)
    previous = record.status
    cycle = record.review_cycle + 1
    _cas(db, record, version, status="SUBMITTED", review_cycle=cycle, reviewed_by=None)
    for rule in rules:
        db.add(ApprovalStep(request_id=record.id, cycle=cycle, sequence=rule.sequence,
            role=rule.role, state="PENDING" if rule.sequence == 1 else "WAITING",
            due_at=utc_now() + STEP_SLA if rule.sequence == 1 else None))
    audit(db, record, actor, "submit", previous,
          {"cycle": cycle, "route": [rule.role for rule in rules]})
    db.commit()
    db.refresh(record)
    return record


def steps(db: Session, record: PurchaseRequest) -> list[ApprovalStep]:
    return list(db.scalars(select(ApprovalStep).where(
        ApprovalStep.request_id == record.id, ApprovalStep.cycle == record.review_cycle
    ).order_by(ApprovalStep.sequence)).all())


def review(db: Session, record: PurchaseRequest, actor: User, *, version: int,
           decision: str, note: str) -> PurchaseRequest:
    if record.version != version:
        raise HTTPException(status_code=409, detail="Stale request version")
    workflow = steps(db, record)
    current = next((step for step in workflow if step.state == "PENDING"), None)
    if current is None:
        raise HTTPException(status_code=409, detail="No pending approval step")
    if current.delegated_to:
        permitted = current.delegated_to == actor.id
    else:
        permitted = actor.role == current.role
    if not permitted:
        raise HTTPException(status_code=403, detail="This approval step is not assigned to you")
    if record.requester_id == actor.id or any(
        step.decided_by == actor.id and step.state == "APPROVED" for step in workflow
    ):
        raise HTTPException(status_code=403, detail="Separation of duties violation")
    other = next((step for step in workflow if step.sequence > current.sequence), None)
    next_state = {"reject": "REJECTED", "request_changes": "CHANGES_REQUESTED"}.get(decision)
    if decision == "approve":
        next_state = "SUBMITTED" if other else "APPROVED"
    if next_state is None:
        raise HTTPException(status_code=422, detail="Unsupported decision")
    previous = record.status
    _cas(db, record, version, status=next_state, reviewed_by=actor.id)
    current.state = "APPROVED" if decision == "approve" else "REJECTED" if decision == "reject" else "CHANGES_REQUESTED"
    current.decided_by = actor.id
    current.decided_at = utc_now()
    if decision == "approve" and other:
        other.state = "PENDING"
        other.due_at = utc_now() + STEP_SLA
    elif decision != "approve":
        for step in workflow:
            if step.state == "WAITING":
                step.state = "CANCELLED"
    audit(db, record, actor, decision, previous,
          {"cycle": record.review_cycle, "step": current.sequence, "role": current.role, "note": note})
    db.commit()
    db.refresh(record)
    return record


def delegate(db: Session, record: PurchaseRequest, actor: User, *, version: int,
             assignee: User) -> PurchaseRequest:
    if record.version != version:
        raise HTTPException(status_code=409, detail="Stale request version")
    pending = next((step for step in steps(db, record) if step.state == "PENDING"), None)
    if pending is None:
        raise HTTPException(status_code=409, detail="No pending approval step")
    if not assignee.active or assignee.role != pending.role or assignee.id == record.requester_id:
        raise HTTPException(status_code=422, detail="Delegate must be an eligible reviewer")
    if any(step.decided_by == assignee.id and step.state == "APPROVED" for step in steps(db, record)):
        raise HTTPException(status_code=422, detail="Delegate already approved a prior step")
    _cas(db, record, version)
    pending.delegated_to = assignee.id
    audit(db, record, actor, "delegate", record.status,
          {"cycle": record.review_cycle, "step": pending.sequence, "assignee_id": assignee.id})
    db.commit()
    db.refresh(record)
    return record


def overdue(db: Session) -> list[tuple[ApprovalStep, PurchaseRequest]]:
    """Active stages past due; query is read-only and never reschedules work implicitly."""
    return list(db.execute(
        select(ApprovalStep, PurchaseRequest)
        .join(PurchaseRequest, PurchaseRequest.id == ApprovalStep.request_id)
        .where(ApprovalStep.state == "PENDING", ApprovalStep.due_at < utc_now(),
               PurchaseRequest.status == "SUBMITTED",
               ApprovalStep.cycle == PurchaseRequest.review_cycle)
        .order_by(ApprovalStep.due_at, ApprovalStep.id)
    ).all())


def escalate(db: Session, record: PurchaseRequest, actor: User, *, version: int,
             assignee: User, reason: str) -> PurchaseRequest:
    """Explicit overdue reassignment; no background or implicit decision is made."""
    if record.version != version:
        raise HTTPException(status_code=409, detail="Stale request version")
    workflow = steps(db, record)
    pending = next((step for step in workflow if step.state == "PENDING"), None)
    if pending is None or record.status != "SUBMITTED":
        raise HTTPException(status_code=409, detail="No pending approval step")
    # SQLite returns naive DateTime values even with timezone=True; stored values are UTC.
    due_at = pending.due_at
    if due_at is not None and due_at.tzinfo is None:
        due_at = due_at.replace(tzinfo=timezone.utc)
    if due_at is None or due_at >= utc_now():
        raise HTTPException(status_code=409, detail="Approval step is not overdue")
    if (not assignee.active or assignee.role != pending.role or
        assignee.id == record.requester_id or assignee.id == pending.delegated_to or
        any(step.decided_by == assignee.id and step.state == "APPROVED" for step in workflow)):
        raise HTTPException(status_code=422, detail="Ineligible reassignment")
    previous_due = pending.due_at
    previous_assignee = pending.delegated_to
    _cas(db, record, version)
    pending.delegated_to = assignee.id
    pending.due_at = utc_now() + STEP_SLA
    audit(db, record, actor, "escalate", record.status, {
        "cycle": record.review_cycle, "step": pending.sequence,
        "from": previous_assignee, "to": assignee.id,
        "original_due_at": previous_due.isoformat(), "new_due_at": pending.due_at.isoformat(),
        "reason": reason,
    })
    db.commit()
    db.refresh(record)
    return record

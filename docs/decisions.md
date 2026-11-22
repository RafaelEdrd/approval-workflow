# Decisions

1. **One request has one active state.** Draft -> submitted -> approved, rejected, or changes requested; changes requested -> edit -> submitted. Terminal decisions are not reversible by this API. This avoids accidental silent edits to approved spending.
2. **Version increments on every mutation.** Reads may be stale; updates are conditioned on the expected version inside the database statement, not only in application memory.
3. **Events share the same transaction.** No successful mutation can omit its audit event under normal transaction semantics.
4. **No mutable role in access token.** Only a user ID is signed. Current role and active status are looked up in the DB on each request.
5. **Narrow scope.** No generic workflow DSL, message bus or pluggable state machines until a concrete requirement justifies it.

6. **Explicit migrations.** Alembic records schema versions; sample users are seeded separately, rather than hidden in application startup.

## v1: immutable review cycles and routes

Routing rules are stored as inclusive cent ranges with ordered roles. Submission materializes a set of steps for one cycle. Later policy changes cannot silently reassign an existing request. Each action verifies the expected version with a SQL CAS update in the same transaction as the step decision and audit entry. Every re-submission creates a new cycle, preserving prior decisions.

A delegate must have the required role, must not be the requester and must not have approved a prior stage. Deadlines are metadata only; there is no scheduler in this release. Overlapping or incomplete routing configuration returns HTTP 409 rather than selecting an arbitrary rule.

## v1.1 RC1: boundaries

Escalation is a deliberate human administrative act after SLA expiry, not an automatic approval or a scheduled transition. The stage role, segregation of duties and expected version still apply; deadlines are stored in UTC.

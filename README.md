# Approval Workflow

[![CI](https://github.com/RafaelEdrd/approval-workflow/actions/workflows/ci.yml/badge.svg)](https://github.com/RafaelEdrd/approval-workflow/actions/workflows/ci.yml)

A purchase approval REST API built with Python, FastAPI and SQLAlchemy.

The project implements configurable approval routes, ordered review stages, separation of duties, delegation, manual escalation and transactional audit history.

**Release:** 1.1.0 RC1

**Status:** Technical demonstration. Not production-certified.

## Overview

Approval processes require more than a status field.

A reliable workflow must identify who can make each decision, prevent unauthorized transitions, preserve previous reviews and handle competing updates without silently overwriting changes.

Approval Workflow addresses these requirements through explicit business rules and a small, auditable domain model.

The application is an API, not a graphical approval platform.

## Technology

- Python 3.11+
- FastAPI and Pydantic
- SQLAlchemy 2
- Alembic migrations
- SQLite for local demonstrations
- Optional PostgreSQL driver
- pytest and Ruff
- GitHub Actions

## Architecture

```text
src/approval_workflow/
  api.py        HTTP routes, validation and dependencies
  approval.py   Routing, review decisions and escalation
  auth.py       Signed demonstration tokens
  models.py     SQLAlchemy entities
  service.py    Data access, authorization and audit helpers
  main.py       ASGI application entry point

migrations/     Versioned database migrations
scripts/        Local database bootstrap and demo token issuance
tests/          API and workflow regression tests
docs/           Engineering decisions
```

The API layer handles HTTP contracts. Domain services enforce workflow rules, while SQLAlchemy models represent persistent state.

## Workflow

A request starts as `DRAFT`.

Once submitted, the system selects a configured approval route based on the request amount and creates ordered review steps.

Reviewers can:

- Approve the active step
- Reject the request
- Request changes

When changes are requested, the requester can edit and resubmit. A new review cycle is created, preserving the previous cycle.

A final approval requires completion of all configured stages.

Approved and rejected requests are terminal within the implemented API.

## Approval Rules

Approval routes are stored in the database using inclusive monetary ranges and ordered reviewer roles.

The local demonstration seeds:

| Amount | Review route |
| --- | --- |
| 1 to 250,000 cents | Approver |
| 250,001 to 1,000,000,000 cents | Approver, then Admin |

Amounts are stored as integer cents to avoid floating-point monetary representation.

Overlapping or incomplete routing configuration is rejected instead of allowing an ambiguous decision.

## Authorization and Separation of Duties

The application distinguishes requester, approver and administrator roles.

A requester cannot approve their own request.

An individual cannot approve multiple stages within the same review cycle.

Delegated reviewers must satisfy the active stage's role requirements and the separation-of-duties checks.

The demonstration access token contains a signed user identifier and expiration. The server loads the user's current role and active status from the database for each authenticated request.

**Security boundary:** this token mechanism is provided for a controlled demonstration. It is not a replacement for an enterprise identity provider, SSO, OAuth2/OIDC infrastructure or centralized credential management.

## Concurrency and Auditability

Every purchase request has a version number.

Mutating operations require the caller to supply the expected version. Database updates use a conditional compare-and-swap operation.

Conflicting updates receive HTTP 409 instead of silently overwriting another user's decision.

State changes, review decisions and their audit events are committed within the same database transaction.

Audit events capture the acting user, action, previous and current statuses, timestamps and relevant decision details.

## Delegation and Escalation

Administrators can delegate the currently pending review to an eligible reviewer.

The system also exposes overdue reviews and supports explicit administrative reassignment after a review deadline.

Each active stage has a 72-hour deadline in the current implementation.

Escalation is intentionally manual. There is no background scheduler, automatic approval or silent reassignment.

## API

| Method | Endpoint | Purpose |
| --- | --- | --- |
| GET | `/health` | Health response |
| GET | `/requests` | List visible requests |
| POST | `/requests` | Create a request |
| GET | `/requests/{id}` | Retrieve a request |
| PUT | `/requests/{id}` | Edit an eligible request |
| POST | `/requests/{id}/submit` | Submit for review |
| POST | `/requests/{id}/review` | Record a review decision |
| GET | `/requests/{id}/steps` | Inspect review steps |
| POST | `/requests/{id}/delegate` | Delegate the active review |
| POST | `/requests/{id}/escalate` | Reassign an overdue review |
| GET | `/requests/{id}/history` | Retrieve audit history |
| GET | `/reviews/overdue` | List overdue active stages |

Protected endpoints require an authorization header:

```http
Authorization: Bearer <demo-token>
```

FastAPI provides interactive API documentation at `/docs` when the application is running.

## Local Setup

Clone the repository:

```bash
git clone https://github.com/RafaelEdrd/approval-workflow.git
cd approval-workflow
```

Create a virtual environment:

```bash
python -m venv .venv
```

Activate it on Windows PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

Or on Linux/macOS:

```bash
source .venv/bin/activate
```

Install dependencies:

```bash
python -m pip install -e ".[dev]"
```

Generate a local secret:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

Set environment variables using your preferred local secret-management method.

For a temporary PowerShell session:

```powershell
$env:APP_SECRET = "<generated-secret>"
$env:DATABASE_URL = "sqlite:///./approval-workflow.db"
```

Never commit real credentials or local environment files.

### Initialize the database

Apply migrations:

```bash
alembic upgrade head
```

Create synthetic demonstration users and approval routes:

```bash
python scripts/init_db.py
```

The bootstrap creates demo users with `example.test` addresses.

### Issue a demonstration token

```bash
python scripts/issue_token.py requester@example.test
```

The script requires the configured `APP_SECRET` and a user already present in the database.

### Start the API

```bash
python -m uvicorn approval_workflow.main:app --reload
```

Open:

```text
http://127.0.0.1:8000/docs
```

The local database and demonstration users are not intended for production.

## Testing

Run the tests:

```bash
python -m pytest -q
```

Run lint checks:

```bash
python -m ruff check .
```

Validate migrations on an isolated database:

```bash
alembic upgrade head
```

Configure `DATABASE_URL` to a disposable database before executing migration experiments.

The project includes regression tests covering authorization, request transitions, concurrent-version checks, audit history, multistage approvals, delegation and deadline escalation.

GitHub Actions runs checks on Python 3.11 and 3.13. The remote CI result should be verified after publication.

## Operational Boundaries

This repository deliberately excludes:

- A graphical administration interface
- Automated notifications and background scheduling
- External identity-provider integration
- Payment execution and purchasing integrations
- Production deployment infrastructure
- A generic workflow definition language

PostgreSQL support is an optional dependency, but successful production database compatibility is not implied by SQLite tests.

Production use would require additional security, operational, database and concurrency validation.

## Project Documents

- [Engineering decisions](docs/decisions.md)
- [Changelog](CHANGELOG.md)
- [Example environment](.env.example)

## License

No open-source license has been granted. All rights are reserved unless an explicit license is added.

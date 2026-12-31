# fastapi-credit-requests

[![CI](https://github.com/juandyoff/fastapi-credit-requests/actions/workflows/ci.yml/badge.svg)](https://github.com/juandyoff/fastapi-credit-requests/actions/workflows/ci.yml)

Approval workflow for personal loan requests in soles. A branch officer submits, an analyst
evaluates and a manager confirms what exceeds the analyst's limits. Months later, an auditor can
see who decided what, with which figures and under which limits.

Python 3.12, FastAPI, SQLModel, PostgreSQL 17, Alembic.

```mermaid
stateDiagram-v2
    [*] --> SUBMITTED: officer submits
    SUBMITTED --> UNDER_REVIEW: analyst takes
    UNDER_REVIEW --> SUBMITTED: analyst or manager releases
    UNDER_REVIEW --> RETURNED: analyst returns
    RETURNED --> SUBMITTED: officer corrects and resubmits
    UNDER_REVIEW --> APPROVED: analyst approves, within limits
    UNDER_REVIEW --> PENDING_MANAGER: analyst approves, over a limit
    UNDER_REVIEW --> REJECTED: analyst rejects
    PENDING_MANAGER --> APPROVED: manager approves
    PENDING_MANAGER --> REJECTED: manager rejects
```

The officer who created a request can also cancel it at any point before the final decision.

## Run it

Requires Docker, and Python 3 for the example.

```bash
cp .env.example .env               # and edit the secrets
docker compose up --build --wait
python examples/walkthrough.py
```

Swagger UI is at `http://localhost:8000/docs`; the contract is committed in
[docs/openapi.json](docs/openapi.json). In a bank, the identity provider would issue the tokens.
To get one locally:

```bash
docker compose exec api python -m credit_requests.devtoken ana analyst
```

| Endpoint | Who | |
|---|---|---|
| `POST /api/v1/credit-requests` | officer | submit |
| `PUT /api/v1/credit-requests/{id}` | officer | correct a returned request and resubmit it |
| `POST /api/v1/credit-requests/{id}/transitions` | depends on the action | take, release, return, approve, reject, cancel |
| `GET /api/v1/credit-requests` | everyone | queue, filtered by status and paged; the DNI is masked |
| `GET /api/v1/credit-requests/{id}` | everyone | terms, installment and why a manager is needed |
| `GET /api/v1/credit-requests/{id}/events` | everyone | audit trail |
| `GET /health` | no token | 200 if the database answers |

Officers only reach the requests they created. The auditor role can read everything and change
nothing.

| Variable | Meaning | Default |
|---|---|---|
| `DATABASE_URL` | SQLAlchemy URL; Compose builds it from `DB_PASSWORD` | required |
| `JWT_SECRET` | key that signs the tokens, 32 characters or more | required |
| `ANALYST_LIMIT` | largest amount an analyst approves alone, in soles | `20000` |
| `MAX_PAYMENT_TO_INCOME` | largest installment an analyst approves alone, as a share of income | `0.30` |
| `LOG_LEVEL` | lowest level written to the log | `INFO` |

## Tests

```bash
python -m venv .venv && . .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest tests/unit                  # rules and tokens, no Docker
pytest                             # plus the service and the API on PostgreSQL in a container
```

`test_workflow.py` has the rules. Two concurrency tests in `test_service.py` hold the row until
every call is waiting for it, so they fail if the `FOR UPDATE` is removed.

After an intended API change, run `python scripts/export_openapi.py`.

## Design decisions

- **The workflow is a table in a module without database or HTTP.** Each allowed move is one row
  with its roles. Anything not listed is refused, and all of it is tested in milliseconds.
- **The audit trail is written with the change and the database protects it.** Both go in one
  transaction, and `UNIQUE (request_id, version)` allows a single event per version. A trigger
  refuses `UPDATE`, `DELETE` and `TRUNCATE`. An approval also stores the figures and the limits in
  force, because the limits are configuration and will change.
- **A decision names the version the person was looking at.** The row lock orders two simultaneous
  clicks, but it cannot tell that the officer changed the amount after the analyst opened the
  screen. An old version gets `409 STALE_VERSION`.
- **Separation of duties compares people, not only roles.** An officer promoted to analyst cannot
  evaluate a request they created, and an analyst promoted to manager cannot confirm their own
  approval.
- **One open request per applicant is a partial unique index.** Checking first and inserting later
  would let two branches in at the same time. It also makes a double click on "submit" harmless.
- **Personal data stays out of errors and logs.** FastAPI's default validation error repeats the
  input, and PostgreSQL's messages quote the row; both are replaced.

Limits: the default limits are examples, not those of any bank, and the installment excludes
insurance and fees. HS256 shares the signing key with whoever issues the tokens; with a real
identity provider it would be RS256 and its public keys. The API connects as the owner of the
tables, who could drop the trigger, so production needs a separate user for migrations.
Disbursement belongs to another system.

## Example

Output of `examples/walkthrough.py`:

```
olga submits a loan of S/ 30,000
   {"status": "SUBMITTED", "installment": "1000.41", "payment_to_income": "0.3126", "manager_reasons": ["AMOUNT", "PAYMENT_TO_INCOME"]}
ana takes it and returns it
   {"status": "UNDER_REVIEW", "analyst": "ana"}
   {"status": "RETURNED"}
olga lowers the amount
   {"status": "SUBMITTED", "installment": "800.33", "payment_to_income": "0.2501", "manager_reasons": ["AMOUNT"]}
ana takes it again, but approves from a screen she opened before the change
   {"status": "UNDER_REVIEW", "version": 5}
   {"status": 409, "code": "STALE_VERSION", "detail": "The request is at version 5, not 2; read it again"}
ana approves the current version and mario confirms
   {"status": "PENDING_MANAGER"}
   {"status": "APPROVED"}
history
   1  olga   SUBMIT    SUBMITTED
   2  ana    TAKE      UNDER_REVIEW
   3  ana    RETURN    RETURNED
   4  olga   RESUBMIT  SUBMITTED
   5  ana    TAKE      UNDER_REVIEW
   6  ana    APPROVE   PENDING_MANAGER
   7  mario  APPROVE   APPROVED
```

## License

MIT

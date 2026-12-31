import time
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlmodel import Session

from credit_requests.errors import AppError, DuplicateRequest, NotFound, StaleVersion
from credit_requests.policy import Policy
from credit_requests.schemas import NewRequest, Resubmission
from credit_requests.service import CreditRequests
from credit_requests.workflow import Action, Actor, Role, Status

OLGA = Actor("olga", Role.OFFICER)
OSCAR = Actor("oscar", Role.OFFICER)
ANA = Actor("ana", Role.ANALYST)

POLICY = Policy(analyst_limit=Decimal("20000"), max_payment_to_income=Decimal("0.30"))
TERMS = {"amount": "8000", "months": 24, "annual_rate": "28.5", "monthly_income": "3200"}


class Desk:
    """Runs each call in its own session, as the API does."""

    def __init__(self, engine):
        self.engine = engine

    def __getattr__(self, name):
        def call(*args):
            with Session(self.engine, expire_on_commit=False) as session:
                return getattr(CreditRequests(session, POLICY), name)(*args)

        return call

    def new(self, actor=OLGA, **terms):
        data = NewRequest(applicant_dni="45678912", applicant_name="Rosa Quispe", **(TERMS | terms))
        return self.submit(actor, data)

    def under_review(self, **terms):
        request = self.new(**terms)
        return self.transition(ANA, request.id, Action.TAKE, request.version, None)


@pytest.fixture
def desk(engine):
    return Desk(engine)


def outcome(call):
    try:
        return call()
    except AppError as error:
        return error


def collide(engine, *calls):
    """Holds the row until every call is waiting for it, so they really overlap."""
    waiting = text("""
        SELECT count(*) FROM pg_stat_activity
        WHERE datname = current_database() AND wait_event_type = 'Lock'
    """)
    with ThreadPoolExecutor(len(calls)) as pool:
        with engine.begin() as holder, engine.connect() as observer:
            holder.execute(text("SELECT 1 FROM credit_request FOR UPDATE"))
            results = [pool.submit(outcome, call) for call in calls]
            deadline = time.monotonic() + 10
            while observer.execute(waiting).scalar_one() < len(calls):
                assert time.monotonic() < deadline, "the calls never waited for the row"
                observer.rollback()
                time.sleep(0.02)
        return [result.result() for result in results]


def test_migration_matches_the_models(database_url, alembic_config):
    command.check(alembic_config)


def test_every_change_leaves_one_event(desk):
    request = desk.under_review()
    desk.transition(ANA, request.id, Action.APPROVE, 2, None)

    events = desk.history(ANA, request.id)
    assert [(e.version, e.action, e.actor, e.from_status, e.to_status) for e in events] == [
        (1, "SUBMIT", "olga", None, "SUBMITTED"),
        (2, "TAKE", "ana", "SUBMITTED", "UNDER_REVIEW"),
        (3, "APPROVE", "ana", "UNDER_REVIEW", "APPROVED"),
    ]


def test_approval_keeps_the_figures_and_the_limits_it_was_based_on(desk):
    request = desk.under_review(amount="25000", months=60, monthly_income="9000")
    pending = desk.transition(ANA, request.id, Action.APPROVE, 2, None)

    assert pending.status == Status.PENDING_MANAGER
    assert desk.history(ANA, request.id)[-1].details == {
        "amount": "25000.00",
        "months": "60",
        "annual_rate": "28.50",
        "monthly_income": "9000.00",
        "installment": str(pending.installment),
        "manager_reasons": ["AMOUNT"],
        "analyst_limit": "20000",
        "max_payment_to_income": "0.30",
    }


def test_resubmission_records_only_what_changed(desk):
    request = desk.under_review()
    desk.transition(ANA, request.id, Action.RETURN, 2, "Payslip is from March")
    terms = Resubmission(version=3, **(TERMS | {"amount": "6500.50"}))
    request = desk.resubmit(OLGA, request.id, terms)

    assert (request.status, request.analyst) == (Status.SUBMITTED, None)
    assert desk.history(OLGA, request.id)[-1].details == {
        "amount": {"from": "8000.00", "to": "6500.50"}
    }


def test_decision_on_terms_that_changed_is_refused(desk):
    request = desk.under_review()
    desk.transition(ANA, request.id, Action.RETURN, 2, "Too much")
    desk.resubmit(OLGA, request.id, Resubmission(version=3, **(TERMS | {"amount": "15000"})))
    desk.transition(ANA, request.id, Action.TAKE, 4, None)

    with pytest.raises(StaleVersion):
        desk.transition(ANA, request.id, Action.APPROVE, 2, None)
    assert desk.get(ANA, request.id).status == Status.UNDER_REVIEW


def test_two_analysts_taking_the_same_request(desk, engine):
    request = desk.new()
    analysts = [Actor(f"analyst{n}", Role.ANALYST) for n in range(8)]
    results = collide(
        engine,
        *[lambda a=a: desk.transition(a, request.id, Action.TAKE, 1, None) for a in analysts],
    )

    errors = [r for r in results if isinstance(r, AppError)]
    assert [e.code for e in errors] == ["INVALID_TRANSITION"] * 7
    assert len(desk.history(ANA, request.id)) == 2


def test_cancelling_while_the_analyst_approves(desk, engine):
    request = desk.under_review()
    results = collide(
        engine,
        lambda: desk.transition(ANA, request.id, Action.APPROVE, 2, None),
        lambda: desk.transition(OLGA, request.id, Action.CANCEL, 2, "Customer changed their mind"),
    )

    assert sum(isinstance(r, AppError) for r in results) == 1
    assert len(desk.history(ANA, request.id)) == 3


def test_applicant_can_only_have_one_open_request(desk):
    first = desk.new()
    with pytest.raises(DuplicateRequest):
        desk.new(actor=OSCAR)

    desk.transition(OLGA, first.id, Action.CANCEL, 1, "Wrong branch")
    assert desk.new(actor=OSCAR).status == Status.SUBMITTED


def test_same_applicant_submitted_at_the_same_time(desk):
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(outcome, [desk.new] * 8))
    assert sum(isinstance(r, DuplicateRequest) for r in results) == 7


def test_officers_do_not_see_requests_of_other_officers(desk):
    request = desk.new()
    assert desk.search(OSCAR, None, 0, 50) == []
    for call in (
        lambda: desk.get(OSCAR, request.id),
        lambda: desk.history(OSCAR, request.id),
        lambda: desk.transition(OSCAR, request.id, Action.CANCEL, 1, "Not mine"),
    ):
        with pytest.raises(NotFound):
            call()


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE credit_request_event SET actor = 'nobody'",
        "DELETE FROM credit_request_event",
        "TRUNCATE credit_request_event",
    ],
)
def test_database_refuses_to_rewrite_history(desk, engine, statement):
    request = desk.new()
    with pytest.raises(DBAPIError, match="append-only"), engine.begin() as connection:
        connection.execute(text(statement))
    assert desk.history(OLGA, request.id)[0].actor == "olga"


def test_failed_event_undoes_the_change(desk, engine):
    request = desk.new()
    with engine.begin() as connection:
        # Occupies version 2, so the event of the next change cannot be saved.
        connection.execute(
            text("""
                INSERT INTO credit_request_event
                    (request_id, version, action, actor, role, to_status, details, at)
                VALUES (:id, 2, 'TAKE', 'x', 'analyst', 'UNDER_REVIEW', '{}', now())
            """),
            {"id": request.id},
        )
    with pytest.raises(DBAPIError):
        desk.transition(ANA, request.id, Action.TAKE, 1, None)
    assert desk.get(ANA, request.id).status == Status.SUBMITTED

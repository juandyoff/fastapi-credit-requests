import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from credit_requests.app import create_app
from credit_requests.auth import issue_token
from credit_requests.config import Settings
from credit_requests.logs import JsonFormatter
from credit_requests.workflow import Actor, Role

SECRET = "a-secret-that-only-exists-in-tests-0123"
URL = "/api/v1/credit-requests"
CONTRACT = Path(__file__).parents[2] / "docs" / "openapi.json"
BODY = {
    "applicant_dni": "45678912",
    "applicant_name": "Rosa Quispe",
    "amount": "8000",
    "months": 24,
    "annual_rate": "28.5",
    "monthly_income": "3200",
}


def headers(name, role):
    return {"Authorization": f"Bearer {issue_token(Actor(name, role), SECRET)}"}


OLGA = headers("olga", Role.OFFICER)
ANA = headers("ana", Role.ANALYST)
MARIO = headers("mario", Role.MANAGER)
ALDO = headers("aldo", Role.AUDITOR)


@pytest.fixture
def client(engine, database_url):
    app = create_app(Settings(database_url=database_url, jwt_secret=SECRET))
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def act(client, who, request_id, action, version, reason=None):
    body = {"action": action, "version": version, "reason": reason}
    return client.post(f"{URL}/{request_id}/transitions", json=body, headers=who)


def test_large_loan_from_submission_to_the_managers_approval(client):
    created = client.post(URL, json=BODY | {"amount": "30000", "months": 48}, headers=OLGA)
    assert created.status_code == 201
    assert created.json()["manager_reasons"] == ["AMOUNT", "PAYMENT_TO_INCOME"]
    path = created.headers["Location"]
    request_id = created.json()["id"]

    assert act(client, ANA, request_id, "TAKE", 1).json()["analyst"] == "ana"
    assert act(client, ANA, request_id, "APPROVE", 2).json()["status"] == "PENDING_MANAGER"
    assert act(client, MARIO, request_id, "APPROVE", 3).json()["status"] == "APPROVED"

    history = client.get(f"{path}/events", headers=ALDO).json()
    assert [(e["actor"], e["to_status"]) for e in history] == [
        ("olga", "SUBMITTED"),
        ("ana", "UNDER_REVIEW"),
        ("ana", "PENDING_MANAGER"),
        ("mario", "APPROVED"),
    ]


def test_returned_request_is_corrected_and_queued_again(client):
    request_id = client.post(URL, json=BODY, headers=OLGA).json()["id"]
    act(client, ANA, request_id, "TAKE", 1)
    act(client, ANA, request_id, "RETURN", 2, "Income does not match the payslip")

    terms = {k: v for k, v in BODY.items() if not k.startswith("applicant")}
    changed = client.put(
        f"{URL}/{request_id}",
        json=terms | {"monthly_income": "2900", "version": 3},
        headers=OLGA,
    )
    assert changed.status_code == 200
    assert (changed.json()["status"], changed.json()["version"]) == ("SUBMITTED", 4)


def test_money_is_shown_the_same_when_created_and_when_read(client):
    created = client.post(URL, json=BODY, headers=OLGA)
    assert created.json()["amount"] == "8000.00"
    assert client.get(created.headers["Location"], headers=OLGA).json() == created.json()


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"applicant_dni": "4567891"}, "applicant_dni"),
        ({"applicant_dni": "٤٥٦٧٨٩١٢"}, "applicant_dni"),
        ({"applicant_name": "   "}, "applicant_name"),
        ({"applicant_name": "Rosa\u0000"}, "applicant_name"),
        ({"amount": "99.99"}, "amount"),
        ({"amount": "1000.001"}, "amount"),
        ({"amount": "NaN"}, "amount"),
        ({"amount": "99999999999"}, "amount"),
        ({"months": 0}, "months"),
        ({"months": 121}, "months"),
        ({"annual_rate": "0"}, "annual_rate"),
        ({"monthly_income": "0"}, "monthly_income"),
        ({"status": "APPROVED"}, "status"),
    ],
)
def test_invalid_input_names_the_field_and_does_not_echo_it(client, change, field):
    response = client.post(URL, json=BODY | change, headers=OLGA)
    assert response.status_code == 422
    assert response.headers["content-type"] == "application/problem+json"
    assert [e["field"] for e in response.json()["errors"]] == [field]
    assert BODY["applicant_dni"] not in response.text


def test_errors_have_a_stable_code(client):
    request_id = client.post(URL, json=BODY, headers=OLGA).json()["id"]
    act(client, ANA, request_id, "TAKE", 1)

    def answer(response):
        return response.status_code, response.json()["code"]

    assert answer(client.post(URL, json=BODY, headers=OLGA)) == (409, "OPEN_REQUEST_EXISTS")
    assert answer(client.post(URL, json=BODY, headers=ANA)) == (403, "NOT_ALLOWED")
    assert answer(act(client, ANA, request_id, "APPROVE", 1)) == (409, "STALE_VERSION")
    assert answer(act(client, ANA, request_id, "TAKE", 2)) == (409, "INVALID_TRANSITION")
    assert answer(act(client, ANA, request_id, "REJECT", 2)) == (422, "REASON_REQUIRED")
    assert answer(act(client, ALDO, request_id, "TAKE", 2)) == (403, "NOT_ALLOWED")
    assert answer(act(client, ANA, 999, "TAKE", 1)) == (404, "NOT_FOUND")
    assert answer(client.get(f"{URL}/{2**63}", headers=ANA)) == (422, "INVALID_INPUT")
    assert answer(client.get("/nothing")) == (404, "NOT_FOUND")
    assert answer(client.delete(f"{URL}/{request_id}", headers=ANA)) == (405, "METHOD_NOT_ALLOWED")


def test_a_token_is_required(client):
    for response in (client.get(URL), client.get(URL, headers={"Authorization": "Bearer x"})):
        assert response.status_code == 401
        assert response.headers["WWW-Authenticate"] == "Bearer"


def test_list_is_paged_and_hides_the_dni(client):
    for last in "123":
        client.post(URL, json=BODY | {"applicant_dni": f"4567891{last}"}, headers=OLGA)

    first = client.get(URL, params={"limit": 2}, headers=ANA).json()
    second = client.get(URL, params={"limit": 2, "after": first["next_after"]}, headers=ANA).json()
    assert [i["applicant_dni"] for i in first["items"]] == ["*****911", "*****912"]
    assert [i["applicant_dni"] for i in second["items"]] == ["*****913"]
    assert second["next_after"] is None
    assert client.get(URL, params={"status": "APPROVED"}, headers=ANA).json()["items"] == []


def test_locked_row_answers_503_instead_of_hanging(client, engine):
    request_id = client.post(URL, json=BODY, headers=OLGA).json()["id"]
    with engine.begin() as other:
        other.execute(text("SELECT 1 FROM credit_request FOR UPDATE"))
        response = act(client, ANA, request_id, "TAKE", 1)
    assert (response.status_code, response.json()["code"]) == (503, "TRY_AGAIN")
    assert response.headers["Retry-After"] == "2"


def test_unexpected_error_is_logged_without_personal_data(client, engine, caplog):
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE credit_request ADD CONSTRAINT x CHECK (months > 90)"))
    try:
        with caplog.at_level(logging.INFO):
            response = client.post(URL, json=BODY, headers=OLGA | {"X-Request-ID": "abc-1"})
    finally:
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE credit_request DROP CONSTRAINT x"))

    assert (response.status_code, response.json()["code"]) == (500, "INTERNAL_ERROR")
    assert response.headers["X-Request-ID"] == "abc-1"
    logged = [JsonFormatter().format(record) for record in caplog.records]
    assert "IntegrityError" in "".join(logged)
    assert BODY["applicant_dni"] not in "".join(logged)


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_health_fails_without_a_database():
    url = "postgresql+psycopg://nobody@localhost:1/none"
    app = create_app(Settings(database_url=url, jwt_secret=SECRET))
    with TestClient(app) as client:
        assert client.get("/health").status_code == 503


def test_published_contract_is_up_to_date(client):
    assert json.loads(CONTRACT.read_text("utf-8")) == client.app.openapi(), (
        "run: python scripts/export_openapi.py"
    )

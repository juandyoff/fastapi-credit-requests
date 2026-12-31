"""A loan above the analyst's limit, from the branch to the manager.

Needs the Compose services running. Uses only the standard library.
"""

import json
import os
import random
import subprocess
from urllib.error import HTTPError
from urllib.request import Request, urlopen

URL = f"http://localhost:{os.getenv('API_PORT', '8000')}/api/v1/credit-requests"
TERMS = {"amount": "30000", "months": 48, "annual_rate": "28.5", "monthly_income": "3200"}


def token(name, role):
    command = ["docker", "compose", "exec", "-T", "api", "python", "-m", "credit_requests.devtoken"]
    return subprocess.run(
        [*command, name, role], check=True, capture_output=True, text=True
    ).stdout.strip()


def call(who, method, path="", body=None):
    request = Request(
        URL + path,
        method=method,
        data=json.dumps(body).encode() if body else None,
        headers={"Authorization": f"Bearer {who}", "Content-Type": "application/json"},
    )
    try:
        with urlopen(request) as response:
            return json.load(response)
    except HTTPError as error:
        return json.load(error)


def show(result, *fields):
    print("  ", json.dumps({field: result[field] for field in fields}))


olga, ana, mario = token("olga", "officer"), token("ana", "analyst"), token("mario", "manager")
FIGURES = ("status", "installment", "payment_to_income", "manager_reasons")

print("olga submits a loan of S/ 30,000")
dni = f"{random.randrange(10**8):08}"
created = call(olga, "POST", "", TERMS | {"applicant_dni": dni, "applicant_name": "Rosa Quispe"})
show(created, *FIGURES)
path = f"/{created['id']}"


def act(who, action, version, reason=None):
    body = {"action": action, "version": version, "reason": reason}
    return call(who, "POST", f"{path}/transitions", body)


print("ana takes it and returns it")
show(act(ana, "TAKE", 1), "status", "analyst")
show(act(ana, "RETURN", 2, "The installment is over 30% of the income"), "status")

print("olga lowers the amount")
show(call(olga, "PUT", path, TERMS | {"amount": "24000", "version": 3}), *FIGURES)

print("ana takes it again, but approves from a screen she opened before the change")
show(act(ana, "TAKE", 4), "status", "version")
show(act(ana, "APPROVE", 2), "status", "code", "detail")

print("ana approves the current version and mario confirms")
show(act(ana, "APPROVE", 5), "status")
final = act(mario, "APPROVE", 6)
show(final, "status")

print("history")
for event in call(mario, "GET", f"{path}/events"):
    print(f"   {event['version']}  {event['actor']:<6} {event['action']:<9} {event['to_status']}")

assert final["status"] == "APPROVED"

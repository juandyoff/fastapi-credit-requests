from datetime import timedelta

import jwt
import pytest

from credit_requests.auth import issue_token, read_token
from credit_requests.errors import NotAuthenticated
from credit_requests.workflow import Actor, Role

SECRET = "a-secret-that-only-exists-in-tests-0123"
ANA = Actor("ana", Role.ANALYST)
VALID = {"sub": "ana", "role": "analyst", "aud": "credit-requests", "exp": 4102444800}


def test_token_identifies_the_actor():
    assert read_token(issue_token(ANA, SECRET), SECRET) == ANA


@pytest.mark.parametrize(
    "token",
    [
        "not-a-token",
        issue_token(ANA, SECRET, timedelta(seconds=-1)),
        issue_token(ANA, "another-secret-also-only-for-tests-456"),
        jwt.encode(VALID | {"aud": "payments"}, SECRET),
        jwt.encode(VALID | {"role": "owner"}, SECRET),
        jwt.encode(VALID | {"sub": ""}, SECRET),
        jwt.encode({k: v for k, v in VALID.items() if k != "exp"}, SECRET),
        jwt.encode({k: v for k, v in VALID.items() if k != "role"}, SECRET),
        jwt.encode(VALID, None, algorithm="none"),
    ],
)
def test_bad_tokens_are_refused(token):
    with pytest.raises(NotAuthenticated):
        read_token(token, SECRET)

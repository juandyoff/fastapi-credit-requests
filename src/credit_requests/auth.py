from datetime import UTC, datetime, timedelta

import jwt

from credit_requests.errors import NotAuthenticated
from credit_requests.workflow import Actor, Role

AUDIENCE = "credit-requests"
ALGORITHM = "HS256"


def read_token(token: str, secret: str) -> Actor:
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            audience=AUDIENCE,
            options={"require": ["exp", "aud", "sub"]},
        )
        role = Role(claims.get("role"))
    except (jwt.InvalidTokenError, ValueError):
        raise NotAuthenticated("The token is not valid or has expired") from None
    if not 0 < len(claims["sub"]) <= 60:
        raise NotAuthenticated("The token is not valid or has expired")
    return Actor(claims["sub"], role)


def issue_token(actor: Actor, secret: str, lifetime: timedelta = timedelta(hours=8)) -> str:
    claims = {
        "sub": actor.name,
        "role": actor.role,
        "aud": AUDIENCE,
        "exp": datetime.now(UTC) + lifetime,
    }
    return jwt.encode(claims, secret, algorithm=ALGORITHM)

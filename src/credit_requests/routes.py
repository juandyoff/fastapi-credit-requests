from collections.abc import Iterator
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text
from sqlmodel import Session

from credit_requests.auth import read_token
from credit_requests.errors import NotAuthenticated
from credit_requests.schemas import (
    MAX_BIGINT,
    Event,
    NewRequest,
    Problem,
    RequestDetail,
    RequestPage,
    Resubmission,
    Transition,
)
from credit_requests.service import CreditRequests
from credit_requests.workflow import Actor, Status

bearer = HTTPBearer(auto_error=False)


def current_actor(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> Actor:
    if credentials is None:
        raise NotAuthenticated("Send a token in the Authorization header")
    secret = request.app.state.settings.jwt_secret.get_secret_value()
    return read_token(credentials.credentials, secret)


def credit_requests(request: Request) -> Iterator[CreditRequests]:
    with Session(request.app.state.engine, expire_on_commit=False) as session:
        yield CreditRequests(session, request.app.state.policy)


Caller = Annotated[Actor, Depends(current_actor)]
Service = Annotated[CreditRequests, Depends(credit_requests)]
RequestId = Annotated[int, Path(ge=1, le=MAX_BIGINT)]


def problems(*statuses: int) -> dict:
    return {
        status: {
            "description": "Problem",
            "content": {"application/problem+json": {"schema": Problem.model_json_schema()}},
        }
        for status in statuses
    }


router = APIRouter(
    prefix="/api/v1/credit-requests", tags=["credit requests"], responses=problems(401, 422)
)
health = APIRouter(tags=["health"])


@router.post("", status_code=201, responses=problems(403, 409))
def submit(
    data: NewRequest, actor: Caller, service: Service, request: Request, response: Response
) -> RequestDetail:
    created = service.submit(actor, data)
    response.headers["Location"] = f"{request.url.path}/{created.id}"
    return created


@router.get("")
def search(
    actor: Caller,
    service: Service,
    status: Status | None = None,
    after: Annotated[int, Query(ge=0, le=MAX_BIGINT)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> RequestPage:
    """Oldest first. Officers only see the requests they created."""
    items = service.search(actor, status, after, limit)
    return RequestPage(items=items, next_after=items[-1].id if len(items) == limit else None)


@router.get("/{request_id}", responses=problems(404))
def get(request_id: RequestId, actor: Caller, service: Service) -> RequestDetail:
    return service.get(actor, request_id)


@router.get("/{request_id}/events", responses=problems(404))
def events(request_id: RequestId, actor: Caller, service: Service) -> list[Event]:
    return service.history(actor, request_id)


@router.put("/{request_id}", responses=problems(403, 404, 409))
def resubmit(
    request_id: RequestId, data: Resubmission, actor: Caller, service: Service
) -> RequestDetail:
    """Correct the terms of a returned request and send it back to the queue."""
    return service.resubmit(actor, request_id, data)


@router.post("/{request_id}/transitions", responses=problems(403, 404, 409))
def transition(
    request_id: RequestId, data: Transition, actor: Caller, service: Service
) -> RequestDetail:
    return service.transition(actor, request_id, data.action, data.version, data.reason)


@health.get("/health", responses=problems(503))
def check(request: Request) -> dict[str, str]:
    with request.app.state.engine.connect() as connection:
        connection.execute(text("SELECT 1"))
    return {"status": "ok"}

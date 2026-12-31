"""Who can move a request from one status to another. No database, no HTTP."""

from dataclasses import dataclass
from enum import StrEnum

from credit_requests.errors import InvalidTransition, NotAllowed, ReasonRequired


class Role(StrEnum):
    OFFICER = "officer"
    ANALYST = "analyst"
    MANAGER = "manager"
    AUDITOR = "auditor"


class Status(StrEnum):
    SUBMITTED = "SUBMITTED"
    UNDER_REVIEW = "UNDER_REVIEW"
    RETURNED = "RETURNED"
    PENDING_MANAGER = "PENDING_MANAGER"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class Action(StrEnum):
    SUBMIT = "SUBMIT"
    TAKE = "TAKE"
    RELEASE = "RELEASE"
    RETURN = "RETURN"
    RESUBMIT = "RESUBMIT"
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    CANCEL = "CANCEL"


@dataclass(frozen=True)
class Actor:
    name: str
    role: Role


S, A, R = Status, Action, Role

TRANSITIONS: dict[tuple[Status, Action], tuple[Status, frozenset[Role]]] = {
    (S.SUBMITTED, A.TAKE): (S.UNDER_REVIEW, frozenset({R.ANALYST})),
    (S.SUBMITTED, A.CANCEL): (S.CANCELLED, frozenset({R.OFFICER})),
    (S.UNDER_REVIEW, A.RELEASE): (S.SUBMITTED, frozenset({R.ANALYST, R.MANAGER})),
    (S.UNDER_REVIEW, A.RETURN): (S.RETURNED, frozenset({R.ANALYST})),
    (S.UNDER_REVIEW, A.APPROVE): (S.APPROVED, frozenset({R.ANALYST})),
    (S.UNDER_REVIEW, A.REJECT): (S.REJECTED, frozenset({R.ANALYST})),
    (S.UNDER_REVIEW, A.CANCEL): (S.CANCELLED, frozenset({R.OFFICER})),
    (S.RETURNED, A.RESUBMIT): (S.SUBMITTED, frozenset({R.OFFICER})),
    (S.RETURNED, A.CANCEL): (S.CANCELLED, frozenset({R.OFFICER})),
    (S.PENDING_MANAGER, A.APPROVE): (S.APPROVED, frozenset({R.MANAGER})),
    (S.PENDING_MANAGER, A.REJECT): (S.REJECTED, frozenset({R.MANAGER})),
    (S.PENDING_MANAGER, A.CANCEL): (S.CANCELLED, frozenset({R.OFFICER})),
}

NEEDS_REASON = {A.RELEASE, A.RETURN, A.REJECT, A.CANCEL}


def next_status(
    status: Status,
    action: Action,
    actor: Actor,
    *,
    created_by: str,
    analyst: str | None,
    needs_manager: bool,
    reason: str | None,
) -> Status:
    if all(actor.role not in roles for (_, a), (_, roles) in TRANSITIONS.items() if a == action):
        raise NotAllowed(f"Role {actor.role} cannot {action}")
    if (status, action) not in TRANSITIONS:
        raise InvalidTransition(f"Cannot {action} a request that is {status}")
    target, roles = TRANSITIONS[status, action]
    if actor.role not in roles:
        raise NotAllowed(f"Role {actor.role} cannot {action} a request that is {status}")
    _check_person(action, actor, created_by, analyst)
    if action in NEEDS_REASON and not reason:
        raise ReasonRequired(f"{action} needs a reason")
    if (status, action) == (S.UNDER_REVIEW, A.APPROVE) and needs_manager:
        return S.PENDING_MANAGER
    return target


def _check_person(action: Action, actor: Actor, created_by: str, analyst: str | None) -> None:
    """Roles can change, so segregation of duties compares people."""
    if actor.role == R.OFFICER:
        if actor.name != created_by:
            raise NotAllowed("Only the officer who created the request can do this")
        return
    if actor.name == created_by:
        raise NotAllowed("Nobody can evaluate a request they created")
    if actor.role == R.ANALYST and action != A.TAKE and actor.name != analyst:
        raise NotAllowed("The request is assigned to another analyst")
    if actor.role == R.MANAGER and action != A.RELEASE and actor.name == analyst:
        raise NotAllowed("The second approval must come from another person")

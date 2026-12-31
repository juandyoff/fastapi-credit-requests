import pytest

from credit_requests.errors import InvalidTransition, NotAllowed, ReasonRequired
from credit_requests.workflow import TRANSITIONS, Action, Actor, Role, Status, next_status

OLGA = Actor("olga", Role.OFFICER)
ANA = Actor("ana", Role.ANALYST)
MARIO = Actor("mario", Role.MANAGER)
PEOPLE = {Role.OFFICER: OLGA, Role.ANALYST: ANA, Role.MANAGER: MARIO}


def move(status, action, actor, *, needs_manager=False, reason="because", **people):
    people = {"created_by": "olga", "analyst": "ana"} | people
    return next_status(status, action, actor, needs_manager=needs_manager, reason=reason, **people)


@pytest.mark.parametrize(("start", "action"), TRANSITIONS)
def test_each_listed_role_can_make_the_transition(start, action):
    target, roles = TRANSITIONS[start, action]
    for role in roles:
        assert move(start, action, PEOPLE[role]) == target


@pytest.mark.parametrize("status", [Status.APPROVED, Status.REJECTED, Status.CANCELLED])
@pytest.mark.parametrize(
    ("action", "actor"),
    [
        (Action.TAKE, ANA),
        (Action.APPROVE, ANA),
        (Action.REJECT, MARIO),
        (Action.CANCEL, OLGA),
        (Action.RESUBMIT, OLGA),
    ],
)
def test_final_statuses_cannot_be_left(status, action, actor):
    with pytest.raises(InvalidTransition):
        move(status, action, actor)


def test_approval_over_the_limits_goes_to_a_manager():
    assert move(Status.UNDER_REVIEW, Action.APPROVE, ANA, needs_manager=True) == (
        Status.PENDING_MANAGER
    )
    assert move(Status.PENDING_MANAGER, Action.APPROVE, MARIO, needs_manager=True) == (
        Status.APPROVED
    )


def test_analyst_cannot_give_the_second_approval():
    with pytest.raises(NotAllowed):
        move(Status.PENDING_MANAGER, Action.APPROVE, ANA)


def test_manager_cannot_skip_the_analyst():
    with pytest.raises(NotAllowed):
        move(Status.UNDER_REVIEW, Action.APPROVE, MARIO)


def test_auditor_cannot_change_anything():
    auditor = Actor("aldo", Role.AUDITOR)
    for start, action in TRANSITIONS:
        with pytest.raises(NotAllowed):
            move(start, action, auditor)


def test_wrong_role_is_reported_before_wrong_status():
    with pytest.raises(NotAllowed):
        move(Status.APPROVED, Action.APPROVE, OLGA)


@pytest.mark.parametrize("action", [Action.APPROVE, Action.REJECT, Action.RETURN, Action.RELEASE])
def test_only_the_assigned_analyst_can_act(action):
    with pytest.raises(NotAllowed, match="assigned to another analyst"):
        move(Status.UNDER_REVIEW, action, ANA, analyst="alba")


def test_nobody_evaluates_their_own_request_even_with_a_new_role():
    with pytest.raises(NotAllowed, match="created"):
        move(Status.SUBMITTED, Action.TAKE, Actor("olga", Role.ANALYST), analyst=None)
    with pytest.raises(NotAllowed, match="created"):
        move(Status.PENDING_MANAGER, Action.APPROVE, Actor("olga", Role.MANAGER))


def test_promoted_analyst_cannot_confirm_their_own_approval():
    with pytest.raises(NotAllowed, match="another person"):
        move(Status.PENDING_MANAGER, Action.APPROVE, Actor("ana", Role.MANAGER))


def test_officer_cannot_cancel_a_colleagues_request():
    with pytest.raises(NotAllowed):
        move(Status.SUBMITTED, Action.CANCEL, Actor("oscar", Role.OFFICER))


@pytest.mark.parametrize(
    ("status", "action", "actor"),
    [
        (Status.UNDER_REVIEW, Action.RETURN, ANA),
        (Status.UNDER_REVIEW, Action.REJECT, ANA),
        (Status.UNDER_REVIEW, Action.RELEASE, MARIO),
        (Status.SUBMITTED, Action.CANCEL, OLGA),
    ],
)
def test_negative_actions_need_a_reason(status, action, actor):
    with pytest.raises(ReasonRequired):
        move(status, action, actor, reason=None)

import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from credit_requests.errors import DuplicateRequest, NotAllowed, NotFound, StaleVersion
from credit_requests.models import CreditRequest, CreditRequestEvent
from credit_requests.policy import ManagerReason, Policy, monthly_installment, payment_to_income
from credit_requests.schemas import NewRequest, RequestDetail, RequestSummary, Resubmission, Terms
from credit_requests.workflow import Action, Actor, Role, Status, next_status

log = logging.getLogger(__name__)

TERMS = tuple(Terms.model_fields)


class CreditRequests:
    """Use cases. Each write is one transaction that saves the change and its audit event."""

    def __init__(self, session: Session, policy: Policy):
        self.session = session
        self.policy = policy

    def submit(self, actor: Actor, data: NewRequest) -> RequestDetail:
        if actor.role != Role.OFFICER:
            raise NotAllowed("Only officers create requests")
        now = datetime.now(UTC)
        request = CreditRequest(
            **data.model_dump(),
            status=Status.SUBMITTED,
            created_by=actor.name,
            version=1,
            created_at=now,
            updated_at=now,
        )
        try:
            with self.session.begin():
                self.session.add(request)
                self.session.flush()
                self._record(request, actor, Action.SUBMIT, None, None, self._terms(request))
        except IntegrityError as error:
            if error.orig.diag.constraint_name != "one_open_request_per_applicant":
                raise
            raise DuplicateRequest("The applicant already has an open request") from None
        self._log(request, actor, Action.SUBMIT, None)
        return self.detail(request)

    def resubmit(self, actor: Actor, request_id: int, data: Resubmission) -> RequestDetail:
        return self._move(actor, request_id, Action.RESUBMIT, data.version, data.reason, data)

    def transition(
        self, actor: Actor, request_id: int, action: Action, version: int, reason: str | None
    ) -> RequestDetail:
        return self._move(actor, request_id, action, version, reason)

    def get(self, actor: Actor, request_id: int) -> RequestDetail:
        return self.detail(self._find(actor, request_id))

    def search(
        self, actor: Actor, status: Status | None, after: int, limit: int
    ) -> list[RequestSummary]:
        query = select(CreditRequest).where(CreditRequest.id > after)
        if actor.role == Role.OFFICER:
            query = query.where(CreditRequest.created_by == actor.name)
        if status:
            query = query.where(CreditRequest.status == status)
        rows = self.session.exec(query.order_by(CreditRequest.id).limit(limit))
        return [
            RequestSummary(**row.model_dump() | {"applicant_dni": "*****" + row.applicant_dni[-3:]})
            for row in rows
        ]

    def history(self, actor: Actor, request_id: int) -> list[CreditRequestEvent]:
        self._find(actor, request_id)
        query = select(CreditRequestEvent).where(CreditRequestEvent.request_id == request_id)
        return list(self.session.exec(query.order_by(CreditRequestEvent.version)))

    def detail(self, request: CreditRequest) -> RequestDetail:
        installment = self._installment(request)
        return RequestDetail(
            **request.model_dump(),
            installment=installment,
            payment_to_income=payment_to_income(installment, request.monthly_income),
            manager_reasons=self._manager_reasons(request),
        )

    def _move(
        self,
        actor: Actor,
        request_id: int,
        action: Action,
        version: int,
        reason: str | None,
        new_terms: Resubmission | None = None,
    ) -> RequestDetail:
        with self.session.begin():
            request = self._find(actor, request_id, lock=True)
            manager_reasons = self._manager_reasons(request)
            before = request.status
            after = next_status(
                before,
                action,
                actor,
                created_by=request.created_by,
                analyst=request.analyst,
                needs_manager=bool(manager_reasons),
                reason=reason,
            )
            if version != request.version:
                raise StaleVersion(
                    f"The request is at version {request.version}, not {version}; read it again"
                )
            details: dict[str, Any] = {}
            if new_terms:
                details = self._change_terms(request, new_terms)
            elif action == Action.APPROVE:
                # The limits are configuration, so the ones in force are kept with the decision.
                details = self._terms(request) | {
                    "installment": str(self._installment(request)),
                    "manager_reasons": manager_reasons,
                    "analyst_limit": str(self.policy.analyst_limit),
                    "max_payment_to_income": str(self.policy.max_payment_to_income),
                }
            if action == Action.TAKE:
                request.analyst = actor.name
            elif after == Status.SUBMITTED:
                request.analyst = None
            request.status = after
            request.version += 1
            request.updated_at = datetime.now(UTC)
            self._record(request, actor, action, before, reason, details)
        self._log(request, actor, action, before)
        return self.detail(request)

    def _find(self, actor: Actor, request_id: int, lock: bool = False) -> CreditRequest:
        query = select(CreditRequest).where(CreditRequest.id == request_id)
        if actor.role == Role.OFFICER:
            query = query.where(CreditRequest.created_by == actor.name)
        if lock:
            query = query.with_for_update()
        request = self.session.exec(query).one_or_none()
        if request is None:
            raise NotFound(f"There is no request {request_id}")
        return request

    def _change_terms(self, request: CreditRequest, new: Resubmission) -> dict[str, Any]:
        changes = {}
        for field in TERMS:
            old_value, new_value = getattr(request, field), getattr(new, field)
            if old_value != new_value:
                setattr(request, field, new_value)
                changes[field] = {"from": str(old_value), "to": str(new_value)}
        return changes

    def _record(
        self,
        request: CreditRequest,
        actor: Actor,
        action: Action,
        before: Status | None,
        reason: str | None,
        details: dict[str, Any],
    ) -> None:
        self.session.add(
            CreditRequestEvent(
                request_id=request.id,
                version=request.version,
                action=action,
                actor=actor.name,
                role=actor.role,
                from_status=before,
                to_status=request.status,
                reason=reason,
                details=details,
                at=request.updated_at,
            )
        )

    def _log(
        self, request: CreditRequest, actor: Actor, action: Action, before: Status | None
    ) -> None:
        log.info(
            "credit request changed",
            extra={
                "credit_request_id": request.id,
                "version": request.version,
                "action": action,
                "actor": actor.name,
                "from_status": before,
                "to_status": request.status,
            },
        )

    def _terms(self, request: CreditRequest) -> dict[str, str]:
        return {field: str(getattr(request, field)) for field in TERMS}

    def _installment(self, request: CreditRequest) -> Decimal:
        return monthly_installment(request.amount, request.annual_rate, request.months)

    def _manager_reasons(self, request: CreditRequest) -> list[ManagerReason]:
        return self.policy.manager_reasons(
            request.amount, self._installment(request), request.monthly_income
        )

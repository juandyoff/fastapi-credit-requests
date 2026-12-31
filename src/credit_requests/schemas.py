from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from credit_requests.policy import CENT, ManagerReason
from credit_requests.workflow import Action, Role, Status

# PostgreSQL cannot store NUL characters in text.
NO_NUL = r"^[^\x00]+$"
Name = Annotated[str, StringConstraints(strip_whitespace=True, max_length=120, pattern=NO_NUL)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500, pattern=NO_NUL)]
# 1500 and 1500.00 are stored, compared and shown the same way.
TwoDecimals = AfterValidator(lambda value: value.quantize(CENT))
Money = Annotated[Decimal, Field(max_digits=12, decimal_places=2), TwoDecimals]
MAX_BIGINT = 2**63 - 1


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Terms(Input):
    amount: Annotated[Money, Field(ge=100, description="Soles")]
    months: int = Field(ge=1, le=120)
    annual_rate: Annotated[Decimal, TwoDecimals] = Field(
        gt=0, le=200, max_digits=5, decimal_places=2, description="Effective annual rate (TEA), %"
    )
    monthly_income: Annotated[Money, Field(gt=0, description="Verified net income, soles")]


class NewRequest(Terms):
    applicant_dni: str = Field(pattern=r"^[0-9]{8}$")
    applicant_name: Name


class Resubmission(Terms):
    version: int = Field(ge=1, description="The version these changes are based on")
    reason: Reason | None = None


class Transition(Input):
    action: Literal[
        Action.TAKE, Action.RELEASE, Action.RETURN, Action.APPROVE, Action.REJECT, Action.CANCEL
    ]
    version: int = Field(ge=1, description="The version the person had on screen")
    reason: Reason | None = Field(
        default=None, description="Required to release, return, reject or cancel"
    )


class RequestSummary(BaseModel):
    id: int
    applicant_dni: str = Field(description="Only the last three digits")
    amount: Decimal
    months: int
    status: Status
    created_by: str
    analyst: str | None
    created_at: datetime


class RequestDetail(RequestSummary):
    applicant_dni: str
    applicant_name: str
    annual_rate: Decimal
    monthly_income: Decimal
    installment: Decimal
    payment_to_income: Decimal
    manager_reasons: list[ManagerReason] = Field(
        description="Why an analyst's approval is not enough; empty if it is"
    )
    version: int
    updated_at: datetime


class RequestPage(BaseModel):
    items: list[RequestSummary]
    next_after: int | None = Field(description="Send it as `after` to get the next page")


class Event(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    version: int
    action: Action
    actor: str
    role: Role
    from_status: Status | None
    to_status: Status
    reason: str | None
    details: dict[str, Any]
    at: datetime


class FieldError(BaseModel):
    field: str
    message: str


class Problem(BaseModel):
    """RFC 9457 error body."""

    title: str
    status: int
    code: str
    detail: str
    errors: list[FieldError] | None = None

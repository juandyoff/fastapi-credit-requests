from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    Enum,
    Identity,
    Index,
    Numeric,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from credit_requests.workflow import Action, Role, Status

OPEN = "status NOT IN ('APPROVED', 'REJECTED', 'CANCELLED')"


def stored(enum):
    return Enum(enum, native_enum=False, length=20)


class CreditRequest(SQLModel, table=True):
    __tablename__ = "credit_request"
    __table_args__ = (
        Index(
            "one_open_request_per_applicant",
            "applicant_dni",
            unique=True,
            postgresql_where=text(OPEN),
        ),
        Index("credit_request_queue", "status", "id"),
        CheckConstraint("amount > 0 AND annual_rate > 0 AND monthly_income > 0 AND months > 0"),
    )

    id: int | None = Field(
        default=None, sa_column=Column(BigInteger, Identity(always=True), primary_key=True)
    )
    applicant_dni: str = Field(max_length=8)
    applicant_name: str = Field(max_length=120)
    amount: Decimal = Field(sa_type=Numeric(12, 2))
    months: int
    annual_rate: Decimal = Field(sa_type=Numeric(5, 2))
    monthly_income: Decimal = Field(sa_type=Numeric(12, 2))
    status: Status = Field(sa_type=stored(Status))
    created_by: str = Field(max_length=60)
    analyst: str | None = Field(default=None, max_length=60)
    version: int
    created_at: datetime = Field(sa_type=DateTime(timezone=True))
    updated_at: datetime = Field(sa_type=DateTime(timezone=True))


class CreditRequestEvent(SQLModel, table=True):
    """One row per change. The database refuses to update or delete them."""

    __tablename__ = "credit_request_event"
    __table_args__ = (UniqueConstraint("request_id", "version"),)

    id: int | None = Field(
        default=None, sa_column=Column(BigInteger, Identity(always=True), primary_key=True)
    )
    request_id: int = Field(sa_type=BigInteger, foreign_key="credit_request.id")
    version: int
    action: Action = Field(sa_type=stored(Action))
    actor: str = Field(max_length=60)
    role: Role = Field(sa_type=stored(Role))
    from_status: Status | None = Field(default=None, sa_type=stored(Status))
    to_status: Status = Field(sa_type=stored(Status))
    reason: str | None = Field(default=None, max_length=500)
    details: dict[str, Any] = Field(sa_type=JSONB)
    at: datetime = Field(sa_type=DateTime(timezone=True))

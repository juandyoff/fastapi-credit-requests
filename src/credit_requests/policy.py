from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

CENT = Decimal("0.01")


class ManagerReason(StrEnum):
    AMOUNT = "AMOUNT"
    PAYMENT_TO_INCOME = "PAYMENT_TO_INCOME"


@dataclass(frozen=True)
class Policy:
    """How far an analyst can go without a manager."""

    analyst_limit: Decimal
    max_payment_to_income: Decimal

    def manager_reasons(
        self, amount: Decimal, installment: Decimal, monthly_income: Decimal
    ) -> list[ManagerReason]:
        reasons = []
        if amount > self.analyst_limit:
            reasons.append(ManagerReason.AMOUNT)
        # Compared without rounding: a ratio of 0.30001 is over a limit of 0.30.
        if installment > self.max_payment_to_income * monthly_income:
            reasons.append(ManagerReason.PAYMENT_TO_INCOME)
        return reasons


def monthly_installment(amount: Decimal, annual_rate: Decimal, months: int) -> Decimal:
    """Level payment (French method). `annual_rate` is an effective rate (TEA) in percent."""
    monthly_rate = (1 + annual_rate / 100) ** (Decimal(1) / 12) - 1
    payment = amount * monthly_rate / (1 - (1 + monthly_rate) ** -months)
    return payment.quantize(CENT, ROUND_HALF_UP)


def payment_to_income(installment: Decimal, monthly_income: Decimal) -> Decimal:
    return (installment / monthly_income).quantize(Decimal("0.0001"), ROUND_HALF_UP)

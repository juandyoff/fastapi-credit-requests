from decimal import Decimal

import pytest

from credit_requests.policy import ManagerReason, Policy, monthly_installment, payment_to_income

POLICY = Policy(analyst_limit=Decimal("20000"), max_payment_to_income=Decimal("0.30"))


def test_one_month_loan_pays_amount_plus_one_month_of_interest():
    # A 12.6825% effective annual rate is 1% a month.
    assert monthly_installment(Decimal("1000"), Decimal("12.6825"), 1) == Decimal("1010.00")


def test_installment_pays_the_loan_off():
    amount, rate, months = Decimal("15000"), Decimal("28.5"), 24
    installment = monthly_installment(amount, rate, months)

    balance = amount
    monthly_rate = (1 + rate / 100) ** (Decimal(1) / 12) - 1
    for _ in range(months):
        balance += balance * monthly_rate - installment

    # Rounding the payment to cents leaves at most a few cents at the end.
    assert abs(balance) < Decimal("0.50")


@pytest.mark.parametrize(
    ("amount", "installment", "income", "expected"),
    [
        ("20000.00", "900.00", "3000.00", []),
        ("20000.01", "900.00", "3000.00", [ManagerReason.AMOUNT]),
        ("20000.00", "900.01", "3000.00", [ManagerReason.PAYMENT_TO_INCOME]),
        ("20000.01", "900.01", "3000.00", [ManagerReason.AMOUNT, ManagerReason.PAYMENT_TO_INCOME]),
    ],
)
def test_manager_is_needed_only_above_the_limits(amount, installment, income, expected):
    assert (
        POLICY.manager_reasons(Decimal(amount), Decimal(installment), Decimal(income)) == expected
    )


def test_payment_to_income_is_rounded_for_display():
    assert payment_to_income(Decimal("1000"), Decimal("3000")) == Decimal("0.3333")

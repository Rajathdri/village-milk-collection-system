from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Iterable, List, Optional, Tuple


CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def as_money(value):
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class AdvanceEligibility:
    eligible: bool
    total_earnings: Decimal
    average_daily_earnings: Decimal
    minimum_amount: Decimal
    maximum_amount: Decimal
    reason: Optional[str]


def calculate_advance_eligibility(
    total_earnings,
    delivery_days,
    lookback_days,
    minimum_delivery_days,
    minimum_percentage,
    minimum_days_multiplier,
    maximum_percentage,
    outstanding_balance,
):
    if lookback_days <= 0:
        raise ValueError("Lookback days must be greater than zero.")
    if minimum_delivery_days < 1 or minimum_delivery_days > lookback_days:
        raise ValueError("Minimum delivery days must fit the lookback period.")

    earnings = as_money(total_earnings)
    outstanding = as_money(outstanding_balance)
    minimum_rate = Decimal(str(minimum_percentage)) / Decimal("100")
    maximum_rate = Decimal(str(maximum_percentage)) / Decimal("100")

    exact_average_daily = earnings / Decimal(lookback_days)
    average_daily = as_money(exact_average_daily)
    minimum_amount = as_money(
        exact_average_daily
        * Decimal(str(minimum_days_multiplier))
        * minimum_rate
    )
    maximum_amount = max(
        ZERO,
        as_money(earnings * maximum_rate - outstanding)
    )

    reason = None
    if delivery_days < minimum_delivery_days:
        reason = (
            f"At least {minimum_delivery_days} accepted delivery days are "
            "required in the eligibility period."
        )
    elif earnings <= ZERO:
        reason = "No eligible milk earnings were found in the eligibility period."
    elif maximum_amount < minimum_amount:
        reason = "The available maximum is below the minimum advance amount."
    elif maximum_amount <= ZERO:
        reason = "There is no advance amount available after outstanding advances."

    return AdvanceEligibility(
        eligible=reason is None,
        total_earnings=earnings,
        average_daily_earnings=average_daily,
        minimum_amount=minimum_amount,
        maximum_amount=maximum_amount,
        reason=reason,
    )


def allocate_advance_deductions(
    advances: Iterable[Tuple[int, Decimal]],
    statement_earnings,
) -> Tuple[List[Tuple[int, Decimal]], Decimal]:
    remaining_earnings = max(ZERO, as_money(statement_earnings))
    deductions = []

    for advance_id, outstanding_amount in advances:
        if remaining_earnings <= ZERO:
            break
        outstanding = max(ZERO, as_money(outstanding_amount))
        deduction = min(outstanding, remaining_earnings)
        if deduction > ZERO:
            deductions.append((advance_id, deduction))
            remaining_earnings = as_money(remaining_earnings - deduction)

    deducted_total = sum((amount for _, amount in deductions), ZERO)
    return deductions, deducted_total

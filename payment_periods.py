from calendar import monthrange
from datetime import date, timedelta


def get_payment_period(value: date) -> tuple[date, date]:
    if value.day <= 15:
        return value.replace(day=1), value.replace(day=15)

    last_day = monthrange(value.year, value.month)[1]
    return value.replace(day=16), value.replace(day=last_day)


def parse_payment_period(start_text: str, end_text: str) -> tuple[date, date]:
    start = date.fromisoformat(start_text)
    end = date.fromisoformat(end_text)
    expected_period = get_payment_period(start)

    if (start, end) != expected_period:
        raise ValueError("Dates must match a complete 1–15 or 16–month-end period.")

    return start, end


def latest_completed_period(today: date) -> tuple[date, date]:
    if today.day >= 16:
        period_date = today.replace(day=1)
    else:
        period_date = today.replace(day=1) - timedelta(days=1)

    return get_payment_period(period_date)


def period_is_complete(period_end: date, today: date) -> bool:
    return period_end < today


def periods_overlap(
    first_start: date,
    first_end: date,
    second_start: date,
    second_end: date,
) -> bool:
    return first_start <= second_end and second_start <= first_end

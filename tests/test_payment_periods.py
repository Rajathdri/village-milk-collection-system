import unittest
from datetime import date

from payment_periods import (
    get_payment_period,
    latest_completed_period,
    parse_payment_period,
    period_is_complete,
    periods_overlap,
)


class PaymentPeriodTests(unittest.TestCase):
    def test_first_half_month(self):
        expected = (date(2026, 1, 1), date(2026, 1, 15))
        self.assertEqual(get_payment_period(date(2026, 1, 1)), expected)
        self.assertEqual(get_payment_period(date(2026, 1, 15)), expected)

    def test_second_half_uses_actual_month_end(self):
        self.assertEqual(
            get_payment_period(date(2026, 2, 16)),
            (date(2026, 2, 16), date(2026, 2, 28)),
        )
        self.assertEqual(
            get_payment_period(date(2024, 2, 29)),
            (date(2024, 2, 16), date(2024, 2, 29)),
        )
        self.assertEqual(
            get_payment_period(date(2026, 4, 30)),
            (date(2026, 4, 16), date(2026, 4, 30)),
        )
        self.assertEqual(
            get_payment_period(date(2026, 1, 31)),
            (date(2026, 1, 16), date(2026, 1, 31)),
        )

    def test_parse_rejects_noncanonical_ranges(self):
        self.assertEqual(
            parse_payment_period("2026-02-16", "2026-02-28"),
            (date(2026, 2, 16), date(2026, 2, 28)),
        )
        with self.assertRaises(ValueError):
            parse_payment_period("2026-02-16", "2026-02-27")
        with self.assertRaises(ValueError):
            parse_payment_period("2026-02-02", "2026-02-15")

    def test_latest_completed_period_respects_half_month_boundary(self):
        self.assertEqual(
            latest_completed_period(date(2026, 3, 1)),
            (date(2026, 2, 16), date(2026, 2, 28)),
        )
        self.assertEqual(
            latest_completed_period(date(2026, 3, 16)),
            (date(2026, 3, 1), date(2026, 3, 15)),
        )

    def test_periods_are_nonoverlapping(self):
        first = get_payment_period(date(2026, 3, 15))
        second = get_payment_period(date(2026, 3, 16))
        self.assertFalse(periods_overlap(*first, *second))
        self.assertTrue(periods_overlap(
            date(2026, 3, 1),
            date(2026, 3, 15),
            date(2026, 3, 15),
            date(2026, 3, 31),
        ))

    def test_exact_and_contained_periods_overlap(self):
        first = (date(2026, 3, 1), date(2026, 3, 15))
        self.assertTrue(periods_overlap(*first, *first))
        self.assertTrue(periods_overlap(
            date(2026, 3, 1),
            date(2026, 3, 31),
            date(2026, 3, 5),
            date(2026, 3, 10),
        ))

    def test_period_is_finalizable_only_after_its_end_date(self):
        first_period_end = date(2026, 12, 15)
        self.assertFalse(period_is_complete(first_period_end, first_period_end))
        self.assertTrue(period_is_complete(
            first_period_end,
            date(2026, 12, 16),
        ))

        second_period_end = date(2026, 12, 31)
        self.assertFalse(period_is_complete(second_period_end, second_period_end))
        self.assertTrue(period_is_complete(
            second_period_end,
            date(2027, 1, 1),
        ))


if __name__ == "__main__":
    unittest.main()

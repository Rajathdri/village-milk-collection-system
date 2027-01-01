import unittest
from decimal import Decimal

from advance_rules import (
    allocate_advance_deductions,
    calculate_advance_eligibility,
)


class AdvanceRuleTests(unittest.TestCase):
    def test_eligibility_uses_configured_formula_and_outstanding_balance(self):
        result = calculate_advance_eligibility(
            total_earnings=Decimal("30000"),
            delivery_days=20,
            lookback_days=30,
            minimum_delivery_days=10,
            minimum_percentage=50,
            minimum_days_multiplier=15,
            maximum_percentage=50,
            outstanding_balance=Decimal("2000"),
        )

        self.assertTrue(result.eligible)
        self.assertEqual(result.average_daily_earnings, Decimal("1000.00"))
        self.assertEqual(result.minimum_amount, Decimal("7500.00"))
        self.assertEqual(result.maximum_amount, Decimal("13000.00"))

    def test_insufficient_delivery_days_prevents_application(self):
        result = calculate_advance_eligibility(
            total_earnings=Decimal("30000"),
            delivery_days=9,
            lookback_days=30,
            minimum_delivery_days=10,
            minimum_percentage=50,
            minimum_days_multiplier=15,
            maximum_percentage=50,
            outstanding_balance=Decimal("0"),
        )

        self.assertFalse(result.eligible)
        self.assertIn("10 accepted delivery days", result.reason)

    def test_minimum_above_maximum_prevents_application(self):
        result = calculate_advance_eligibility(
            total_earnings=Decimal("1000"),
            delivery_days=10,
            lookback_days=30,
            minimum_delivery_days=10,
            minimum_percentage=50,
            minimum_days_multiplier=15,
            maximum_percentage=50,
            outstanding_balance=Decimal("400"),
        )

        self.assertFalse(result.eligible)
        self.assertEqual(result.maximum_amount, Decimal("100.00"))

    def test_deductions_are_capped_and_carry_forward_oldest_first(self):
        deductions, total = allocate_advance_deductions(
            [
                (11, Decimal("80.00")),
                (12, Decimal("70.00")),
            ],
            Decimal("100.00"),
        )

        self.assertEqual(
            deductions,
            [(11, Decimal("80.00")), (12, Decimal("20.00"))],
        )
        self.assertEqual(total, Decimal("100.00"))

    def test_no_advance_deduction_exceeds_statement_earnings(self):
        deductions, total = allocate_advance_deductions(
            [(11, Decimal("75.00"))],
            Decimal("0.00"),
        )

        self.assertEqual(deductions, [])
        self.assertEqual(total, Decimal("0.00"))


if __name__ == "__main__":
    unittest.main()

import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import app as application


class FakeDistributionCursor:
    def __init__(self):
        self.current_results = []
        self.rowcount = 0
        self.payments = []
        self.paid_statements = []
        self.allocation_update = None
        self.transfer_status = None

    def execute(self, query, params=None):
        normalized_query = " ".join(query.split())
        self.current_results = []
        self.rowcount = 1

        if "FROM operator_payment_transfers" in normalized_query:
            self.current_results = [{
                "transfer_id": 14,
                "dairy_id": 23,
                "status": "Pending",
            }]
        elif "FROM operator_payment_transfer_allocations a" in normalized_query:
            self.current_results = [
                {
                    "statement_id": 101,
                    "amount_allocated": Decimal("80.00"),
                    "net_payable": Decimal("100.00"),
                    "status": "Finalized",
                },
                {
                    "statement_id": 102,
                    "amount_allocated": Decimal("70.00"),
                    "net_payable": Decimal("100.00"),
                    "status": "Finalized",
                },
            ]
        elif "FROM payments" in normalized_query:
            self.current_results = [
                {"statement_id": 101, "total_paid": Decimal("20.00")},
                {"statement_id": 102, "total_paid": Decimal("30.00")},
            ]
        elif "SELECT SUM(distributed_at IS NULL)" in normalized_query:
            self.current_results = [{
                "pending_count": 0,
                "allocation_count": 2,
            }]
        elif normalized_query.startswith("INSERT INTO payments"):
            self.payments.append(params)
        elif normalized_query.startswith("UPDATE payment_statements"):
            self.paid_statements.append(params[0])
        elif normalized_query.startswith(
            "UPDATE operator_payment_transfer_allocations"
        ):
            self.allocation_update = params
            self.rowcount = 2
        elif normalized_query.startswith("UPDATE operator_payment_transfers"):
            self.transfer_status = params[0]

    def fetchone(self):
        return self.current_results[0] if self.current_results else None

    def fetchall(self):
        return self.current_results

    def close(self):
        pass


class FakeDistributionConnection:
    def __init__(self, cursor):
        self.fake_cursor = cursor
        self.committed = False
        self.rolled_back = False

    def cursor(self, dictionary=False):
        return self.fake_cursor

    def start_transaction(self):
        pass

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True

    def close(self):
        pass


class FakeDistributionReadCursor(FakeDistributionCursor):
    def execute(self, query, params=None):
        self.current_results = [
            {
                "transfer_id": 14,
                "total_amount": Decimal("250.00"),
                "transfer_date": date(2026, 1, 1),
                "transfer_method": "Cash",
                "transfer_status": "Pending",
                "dairy_name": "North Dairy",
                "statement_id": 101,
                "amount_allocated": Decimal("80.00"),
                "distributed_at": None,
                "distribution_method": None,
                "period_start": date(2025, 12, 1),
                "period_end": date(2025, 12, 15),
                "farmer_id": 42,
                "dairy_farmer_no": 7,
                "farmer_name": "Sample Farmer",
            },
            {
                "transfer_id": 14,
                "total_amount": Decimal("250.00"),
                "transfer_date": date(2026, 1, 1),
                "transfer_method": "Cash",
                "transfer_status": "Pending",
                "dairy_name": "North Dairy",
                "statement_id": 102,
                "amount_allocated": Decimal("70.00"),
                "distributed_at": None,
                "distribution_method": None,
                "period_start": date(2025, 12, 16),
                "period_end": date(2025, 12, 31),
                "farmer_id": 42,
                "dairy_farmer_no": 7,
                "farmer_name": "Sample Farmer",
            },
        ]


class OperatorPaymentDistributionTests(unittest.TestCase):
    def test_confirmation_pays_all_pending_statements_for_farmer(self):
        cursor = FakeDistributionCursor()
        connection = FakeDistributionConnection(cursor)
        old_testing = application.app.config["TESTING"]
        application.app.config["TESTING"] = True

        try:
            with patch.object(
                application.login_manager,
                "_user_callback",
                return_value=application.User(9, "operator", "operator"),
            ), patch.object(
                application,
                "get_connection",
                return_value=connection,
            ):
                client = application.app.test_client()
                with client.session_transaction() as session:
                    session["_user_id"] = "9"
                    session["_fresh"] = True

                response = client.post(
                    "/operator-payment-distributions",
                    data={
                        "transfer_id": "14",
                        "farmer_id": "42",
                        "distribution_method": "Cash",
                    },
                )
        finally:
            application.app.config["TESTING"] = old_testing

        self.assertEqual(response.status_code, 302)
        self.assertTrue(connection.committed)
        self.assertFalse(connection.rolled_back)
        self.assertEqual(len(cursor.payments), 2)
        self.assertEqual(
            [payment[0] for payment in cursor.payments],
            [101, 102],
        )
        self.assertEqual(cursor.paid_statements, [101, 102])
        self.assertEqual(cursor.allocation_update[-2:], (101, 102))
        self.assertEqual(cursor.transfer_status, "Distributed")
        self.assertTrue(all(payment[2] == date.today() for payment in cursor.payments))

    def test_page_groups_multiple_statements_into_one_farmer_distribution(self):
        cursor = FakeDistributionReadCursor()
        connection = FakeDistributionConnection(cursor)
        old_testing = application.app.config["TESTING"]
        application.app.config["TESTING"] = True

        try:
            with patch.object(
                application.login_manager,
                "_user_callback",
                return_value=application.User(9, "operator", "operator"),
            ), patch.object(
                application,
                "get_connection",
                return_value=connection,
            ), patch.object(
                application,
                "render_template",
                return_value="rendered",
            ) as render_template:
                client = application.app.test_client()
                with client.session_transaction() as session:
                    session["_user_id"] = "9"
                    session["_fresh"] = True

                response = client.get("/operator-payment-distributions")
        finally:
            application.app.config["TESTING"] = old_testing

        self.assertEqual(response.status_code, 200)
        distributions = render_template.call_args.kwargs["distributions"]
        self.assertEqual(len(distributions), 1)
        self.assertEqual(distributions[0]["pending_amount"], Decimal("150.00"))
        self.assertEqual(len(distributions[0]["period_labels"]), 2)


if __name__ == "__main__":
    unittest.main()

import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import app as application


class FakeFarmerPaymentCursor:
    def __init__(self, statements, payments, dairies=None):
        self.statements = statements
        self.payments = payments
        self.dairies = dairies or []
        self.current_results = []

    def execute(self, query, params=None):
        if "FROM dairies" in query and "WHERE d.created_by_user_id = %s" in query:
            self.current_results = self.dairies
        elif "FROM dairies" in query and "WHERE dairy_id = %s" in query:
            self.current_results = [{
                "dairy_id": 23,
                "dairy_name": "North Dairy",
                "dairy_code": "NORTH-01",
            }]
        elif "FROM payment_statements ps" in query:
            self.current_results = self.statements
        elif "FROM payments" in query:
            self.current_results = self.payments
        elif "FROM operator_payment_transfer_allocations" in query:
            self.current_results = []
        else:
            raise AssertionError(f"Unexpected query: {query}")

    def fetchone(self):
        return self.current_results[0] if self.current_results else None

    def fetchall(self):
        return self.current_results

    def close(self):
        pass


class FakeFarmerPaymentConnection:
    def __init__(self, cursor):
        self.fake_cursor = cursor

    def cursor(self, dictionary=False):
        return self.fake_cursor

    def rollback(self):
        pass

    def close(self):
        pass


def statement(statement_id, farmer_id, status, net_payable):
    return {
        "statement_id": statement_id,
        "farmer_id": farmer_id,
        "period_start": date(2026, 12, 1),
        "period_end": date(2026, 12, 15),
        "net_payable": Decimal(net_payable),
        "status": status,
        "farmer_name": f"Farmer {farmer_id}",
        "dairy_farmer_no": farmer_id,
        "dairy_id": 23,
        "dairy_name": "North Dairy",
    }


class FarmerPaymentSelectionTests(unittest.TestCase):
    def test_page_lists_only_farmers_with_pending_finalized_balances(self):
        cursor = FakeFarmerPaymentCursor(
            statements=[
                statement(101, 7, "Finalized", "100.00"),
                statement(102, 7, "Finalized", "50.00"),
                statement(103, 8, "Finalized", "70.00"),
                statement(104, 9, "Paid", "90.00"),
            ],
            payments=[
                {
                    "statement_id": 101,
                    "payment_id": 301,
                    "total_paid": Decimal("10.00"),
                },
                {
                    "statement_id": 103,
                    "payment_id": 302,
                    "total_paid": Decimal("70.00"),
                },
            ],
        )
        connection = FakeFarmerPaymentConnection(cursor)
        old_testing = application.app.config["TESTING"]
        application.app.config["TESTING"] = True

        try:
            with patch.object(
                application.login_manager,
                "_user_callback",
                return_value=application.User(9, "administrator", "administrator"),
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

                response = client.get(
                    "/record-farmer-payment/farmer?dairy_id=23"
                )
        finally:
            application.app.config["TESTING"] = old_testing

        self.assertEqual(response.status_code, 200)
        farmers = render_template.call_args.kwargs["farmers"]
        self.assertEqual(len(farmers), 1)
        self.assertEqual(farmers[0]["farmer_id"], 7)
        self.assertEqual(farmers[0]["remaining"], Decimal("140.00"))

    def test_record_payment_page_renders_without_date_filter_context(self):
        cursor = FakeFarmerPaymentCursor(statements=[], payments=[])
        connection = FakeFarmerPaymentConnection(cursor)
        old_testing = application.app.config["TESTING"]
        application.app.config["TESTING"] = True

        try:
            with patch.object(
                application.login_manager,
                "_user_callback",
                return_value=application.User(9, "administrator", "administrator"),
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

                response = client.get("/record-farmer-payment")
        finally:
            application.app.config["TESTING"] = old_testing

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, b"rendered")
        self.assertNotIn("from_filter", render_template.call_args.kwargs)
        self.assertNotIn("to_filter", render_template.call_args.kwargs)
        self.assertNotIn("month_filter", render_template.call_args.kwargs)

    def test_record_payment_lists_only_dairies_with_outstanding_payables(self):
        payable = statement(201, 8, "Finalized", "70.00")
        payable["dairy_id"] = 24
        payable["dairy_name"] = "Payable Dairy"
        fully_paid = statement(202, 7, "Finalized", "100.00")
        paid = statement(203, 9, "Paid", "90.00")
        cursor = FakeFarmerPaymentCursor(
            statements=[payable, fully_paid, paid],
            payments=[{
                "statement_id": 202,
                "payment_id": 301,
                "total_paid": Decimal("100.00"),
            }],
            dairies=[
                {
                    "dairy_id": 23,
                    "dairy_name": "Fully Paid Dairy",
                    "dairy_code": "PAID-23",
                    "operator_user_id": None,
                    "operator_name": None,
                },
                {
                    "dairy_id": 24,
                    "dairy_name": "Payable Dairy",
                    "dairy_code": "DUE-24",
                    "operator_user_id": None,
                    "operator_name": None,
                },
                {
                    "dairy_id": 25,
                    "dairy_name": "Recorded Dairy",
                    "dairy_code": "REC-25",
                    "operator_user_id": None,
                    "operator_name": None,
                },
            ],
        )
        connection = FakeFarmerPaymentConnection(cursor)
        old_testing = application.app.config["TESTING"]
        application.app.config["TESTING"] = True

        try:
            with patch.object(
                application.login_manager,
                "_user_callback",
                return_value=application.User(9, "administrator", "administrator"),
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

                response = client.get("/record-farmer-payment")
                fully_paid_response = client.get(
                    "/record-farmer-payment?dairy_id=23"
                )
        finally:
            application.app.config["TESTING"] = old_testing

        self.assertEqual(response.status_code, 200)
        dairies = render_template.call_args.kwargs["dairies"]
        self.assertEqual(
            [dairy["dairy_id"] for dairy in dairies],
            [24]
        )
        self.assertEqual(fully_paid_response.status_code, 302)
        self.assertNotIn(
            "dairy_id",
            fully_paid_response.headers["Location"]
        )

    def test_one_farmer_target_is_enabled_and_opens_selection_page(self):
        with application.app.test_request_context("/record-farmer-payment"):
            rendered = application.app.jinja_env.get_template(
                "record_farmer_payment.html"
            ).render(
                dairies=[],
                selected_dairy={
                    "dairy_id": 23,
                    "dairy_name": "North Dairy",
                    "dairy_code": "NORTH-01",
                    "operator_user_id": None,
                    "operator_name": None,
                },
                selected_dairy_id=23,
                statements=[],
                operator_transfer_total=Decimal("0"),
                operator_transfers=[],
                payment_methods=application.PAYMENT_METHOD_OPTIONS,
            )

        self.assertIn('<option value="farmer">One farmer</option>', rendered)
        self.assertIn('"/record-farmer-payment/farmer"', rendered)


if __name__ == "__main__":
    unittest.main()

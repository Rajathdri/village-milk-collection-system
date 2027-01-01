import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import app as application
from payment_periods import latest_completed_period, get_payment_period


class FakeFarmerManagementCursor:
    def __init__(self):
        self.current_results = []
        self.current_period = get_payment_period(date.today())
        self.previous_period = latest_completed_period(date.today())

    def execute(self, query, params=None):
        self.current_results = []
        if "FROM payment_period_closures" in query:
            return
        if query.lstrip().startswith("SELECT dairy_id, dairy_name, dairy_code"):
            self.current_results = [{
                "dairy_id": 23,
                "dairy_name": "North Dairy",
                "dairy_code": "NORTH-01",
            }]
        elif "COUNT(*) AS total_farmers" in query:
            self.current_results = [{"total_farmers": 1}]
        elif "FROM farmers f" in query and "ORDER BY f.dairy_farmer_no" in query:
            self.current_results = [{
                "farmer_id": 101,
                "dairy_farmer_no": 2,
                "name": "Sample Farmer",
                "village": "North Village",
                "address": "Main Road",
                "phone": "1234567890",
                "email": "farmer@example.invalid",
                "created_at": None,
                "username": "farmer2",
                "is_active": 1,
                "dairy_name": "North Dairy",
                "dairy_code": "NORTH-01",
            }]
        elif "FROM deliveries d" in query:
            self.current_results = [{
                "current_amount": Decimal("75.00"),
                "previous_amount": Decimal("25.00"),
            }]
        elif "FROM deliveries" in query and "farmer_id IN" in query:
            self.current_results = [{
                "farmer_id": 101,
                "current_amount": Decimal("75.00"),
                "previous_amount": Decimal("25.00"),
            }]
        elif "FROM payment_statements ps" in query:
            self.current_results = [
                {
                    "statement_id": 91,
                    "farmer_id": 101,
                    "period_start": self.current_period[0],
                    "period_end": self.current_period[1],
                    "status": "Finalized",
                    "net_payable": Decimal("75.00"),
                    "total_paid": Decimal("0.00"),
                    "pending_operator_amount": Decimal("0.00"),
                },
                {
                    "statement_id": 90,
                    "farmer_id": 101,
                    "period_start": self.previous_period[0],
                    "period_end": self.previous_period[1],
                    "status": "Paid",
                    "net_payable": Decimal("25.00"),
                    "total_paid": Decimal("25.00"),
                    "pending_operator_amount": Decimal("0.00"),
                },
            ]
        else:
            raise AssertionError(f"Unexpected query: {query}")

    def fetchone(self):
        return self.current_results[0] if self.current_results else None

    def fetchall(self):
        return self.current_results

    def close(self):
        pass


class FakeFarmerManagementConnection:
    def __init__(self, cursor):
        self.fake_cursor = cursor

    def cursor(self, dictionary=False):
        return self.fake_cursor

    def close(self):
        pass


class FakeCollectionDetailCursor:
    def __init__(self):
        self.current_results = []

    def execute(self, query, params=None):
        if "FROM farmers f" in query:
            self.current_results = [{
                "farmer_id": 101,
                "dairy_farmer_no": 2,
                "name": "Sample Farmer",
                "village": "North Village",
                "dairy_id": 23,
                "dairy_name": "North Dairy",
                "dairy_code": "NORTH-01",
            }]
        elif "FROM deliveries d" in query:
            self.current_results = [{
                "delivery_id": 501,
                "farmer_id": 101,
                "dairy_farmer_no": 2,
                "farmer_name": "Sample Farmer",
                "delivery_date": date(2026, 12, 27),
                "shift": "morning",
                "litres": Decimal("8.00"),
                "fat": Decimal("4.20"),
                "rate_per_litre": Decimal("32.00"),
                "amount": Decimal("256.00"),
                "status": "Accepted",
            }]
        else:
            raise AssertionError(f"Unexpected query: {query}")

    def fetchone(self):
        return self.current_results[0] if self.current_results else None

    def fetchall(self):
        return self.current_results

    def close(self):
        pass


class FarmerManagementPeriodTests(unittest.TestCase):
    def test_selected_dairy_shows_period_amounts_and_statement_statuses(self):
        cursor = FakeFarmerManagementCursor()
        connection = FakeFarmerManagementConnection(cursor)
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

                response = client.get("/view-farmers?dairy_id=23")
        finally:
            application.app.config["TESTING"] = old_testing

        self.assertEqual(response.status_code, 200)
        context = render_template.call_args.kwargs
        self.assertEqual(context["selected_dairy"]["dairy_id"], 23)
        self.assertEqual(context["period_totals"]["current_amount"], Decimal("75.00"))
        self.assertEqual(context["period_totals"]["previous_amount"], Decimal("25.00"))
        farmer = context["farmers"][0]
        self.assertEqual(farmer["current_status"], "Finalized")
        self.assertEqual(farmer["previous_status"], "Paid")

    def test_farmer_collection_records_include_milk_quality_and_amount(self):
        cursor = FakeCollectionDetailCursor()
        connection = FakeFarmerManagementConnection(cursor)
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

                response = client.get("/farmer/101/collection-records")
        finally:
            application.app.config["TESTING"] = old_testing

        self.assertEqual(response.status_code, 200)
        record = render_template.call_args.kwargs["records"][0]
        self.assertEqual(record["delivery_id"], 501)
        self.assertEqual(record["farmer_name"], "Sample Farmer")
        self.assertEqual(record["fat"], Decimal("4.20"))
        self.assertEqual(record["amount"], Decimal("256.00"))


if __name__ == "__main__":
    unittest.main()

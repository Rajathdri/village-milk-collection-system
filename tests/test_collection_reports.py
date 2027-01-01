import unittest
from datetime import date, datetime
from decimal import Decimal
from unittest.mock import patch

import app as application
from app import summarize_collection_records


class FakeCollectionCursor:
    def __init__(self, dairy, deliveries):
        self.dairy = dairy
        self.deliveries = deliveries
        self.executed = []
        self.current_results = []

    def execute(self, query, params=None):
        self.executed.append((query, params))
        if "COUNT(*) AS pending_count" in query:
            self.current_results = [{"pending_count": 0}]
        elif "FROM dairies" in query:
            self.current_results = [self.dairy] if self.dairy else []
        else:
            self.current_results = self.deliveries

    def fetchone(self):
        return self.current_results[0] if self.current_results else None

    def fetchall(self):
        return self.current_results

    def close(self):
        pass


class FakeCollectionConnection:
    def __init__(self, cursor):
        self.fake_cursor = cursor

    def cursor(self, dictionary=False):
        return self.fake_cursor

    def close(self):
        pass


class FakeDashboardCursor:
    def __init__(self, responses):
        self.responses = responses
        self.executed = []
        self.current_results = []

    def execute(self, query, params=None):
        self.executed.append((query, params))
        if "COUNT(*) AS pending_count" in query:
            self.current_results = [{"pending_count": 0}]
            return
        self.current_results = self.responses[len(self.executed) - 1]

    def fetchone(self):
        return self.current_results[0] if self.current_results else None

    def fetchall(self):
        return self.current_results

    def close(self):
        pass


class CollectionReportTests(unittest.TestCase):
    def test_summary_totals_include_only_accepted_deliveries(self):
        summary = summarize_collection_records([
            {
                "status": "Accepted",
                "litres": Decimal("5.00"),
                "amount": Decimal("40.00"),
            },
            {
                "status": "Accepted",
                "litres": Decimal("8.00"),
                "amount": Decimal("64.00"),
            },
            {
                "status": "Rejected",
                "litres": Decimal("3.00"),
                "amount": Decimal("0.00"),
            },
        ])

        self.assertEqual(summary["total_deliveries"], 3)
        self.assertEqual(summary["accepted_deliveries"], 2)
        self.assertEqual(summary["rejected_deliveries"], 1)
        self.assertEqual(summary["total_litres"], Decimal("13.00"))
        self.assertEqual(summary["total_amount"], Decimal("104.00"))

    def test_empty_shift_summary_is_zeroed(self):
        summary = summarize_collection_records([])

        self.assertEqual(summary["total_deliveries"], 0)
        self.assertEqual(summary["accepted_deliveries"], 0)
        self.assertEqual(summary["rejected_deliveries"], 0)
        self.assertEqual(summary["total_litres"], Decimal("0.00"))
        self.assertEqual(summary["total_amount"], Decimal("0.00"))

    def test_detail_route_scopes_dairy_and_filters_date_and_shift(self):
        dairy = {
            "dairy_id": 23,
            "dairy_name": "North Dairy",
            "dairy_code": "NORTH-01",
            "address": "Main Road",
        }
        delivery = {
            "delivery_id": 52,
            "delivery_date": date(2026, 12, 26),
            "shift": "evening",
            "litres": Decimal("6.50"),
            "fat": Decimal("4.20"),
            "rate_per_litre": Decimal("33.60"),
            "amount": Decimal("218.40"),
            "status": "Accepted",
            "created_at": datetime(2026, 12, 26, 18, 30),
            "dairy_farmer_no": 2,
            "farmer_name": "Sample Farmer",
            "village": "North Village",
            "phone": "1234567890",
            "recorded_by": "Operator",
        }
        cursor = FakeCollectionCursor(dairy, [delivery])
        connection = FakeCollectionConnection(cursor)
        old_testing = application.app.config["TESTING"]
        application.app.config["TESTING"] = True

        try:
            with patch.object(
                application.login_manager,
                "_user_callback",
                return_value=application.User(7, "administrator", "administrator")
            ), patch.object(
                application,
                "get_connection",
                return_value=connection
            ):
                client = application.app.test_client()
                with client.session_transaction() as session:
                    session["_user_id"] = "7"
                    session["_fresh"] = True

                response = client.get(
                    "/secretary/dairy/23/collection-report"
                    "?collection_date=2026-12-26&shift=evening"
                )
        finally:
            application.app.config["TESTING"] = old_testing

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Sample Farmer", response.data)
        self.assertIn(b"North Dairy Collection Report", response.data)
        self.assertEqual(cursor.executed[0][1], (23, 7))
        self.assertIn("created_by_user_id = %s", cursor.executed[0][0])
        self.assertEqual(cursor.executed[1][1], (23, date(2026, 12, 26), "evening"))

    def test_detail_route_rejects_all_shifts(self):
        old_testing = application.app.config["TESTING"]
        application.app.config["TESTING"] = True

        try:
            with patch.object(
                application.login_manager,
                "_user_callback",
                return_value=application.User(7, "administrator", "administrator")
            ), patch.object(
                application,
                "get_connection",
                side_effect=AssertionError("Invalid shift must not query the database")
            ):
                client = application.app.test_client()
                with client.session_transaction() as session:
                    session["_user_id"] = "7"
                    session["_fresh"] = True

                response = client.get(
                    "/secretary/dairy/23/collection-report"
                    "?collection_date=2026-12-26&shift=all"
                )
        finally:
            application.app.config["TESTING"] = old_testing

        self.assertEqual(response.status_code, 302)
        self.assertIn("shift=morning", response.headers["Location"])

    def test_dashboard_uses_selected_date_for_dairy_totals(self):
        dairy = {
            "dairy_id": 23,
            "dairy_code": "NORTH-01",
            "dairy_name": "North Dairy",
            "address": "Main Road",
            "created_at": datetime(2026, 12, 20),
            "operator_name": "Operator",
            "phone": "1234567890",
            "total_farmers": 2,
        }
        dashboard_stats = {
            "total_dairies": 1,
            "active_dairies": 1,
            "total_farmers": 2,
            "today_total_litres": Decimal("12.50"),
            "today_total_amount": Decimal("420.00"),
        }
        dairy_performance = [{
            "dairy_id": 23,
            "dairy_name": "North Dairy",
            "total_farmers": 2,
            "today_litres": Decimal("12.50"),
            "today_amount": Decimal("420.00"),
        }]
        monthly_trend = [{
            "collection_month": "2026-12",
            "total_litres": Decimal("12.50"),
        }]
        collection_summary = [{
            "dairy_id": 23,
            "dairy_name": "North Dairy",
            "accepted_deliveries": 2,
            "total_litres": Decimal("12.50"),
            "total_amount": Decimal("420.00"),
        }]
        cursor = FakeDashboardCursor([
            [dairy],
            [dashboard_stats],
            dairy_performance,
            monthly_trend,
            collection_summary,
        ])
        connection = FakeCollectionConnection(cursor)
        old_testing = application.app.config["TESTING"]
        application.app.config["TESTING"] = True

        try:
            with patch.object(
                application.login_manager,
                "_user_callback",
                return_value=application.User(7, "administrator", "administrator")
            ), patch.object(
                application,
                "get_connection",
                return_value=connection
            ):
                client = application.app.test_client()
                with client.session_transaction() as session:
                    session["_user_id"] = "7"
                    session["_fresh"] = True

                response = client.get("/secretary?collection_date=2026-12-26")
        finally:
            application.app.config["TESTING"] = old_testing

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Accepted collection totals for 26 Dec 2026", response.data)
        self.assertIn(b"North Dairy", response.data)
        self.assertIn(b"View more", response.data)
        self.assertEqual(cursor.executed[4][1], (date(2026, 12, 26), 7))


if __name__ == "__main__":
    unittest.main()

import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import patch

import app as application
from advance_rules import AdvanceEligibility


class FakeAdvanceCursor:
    def __init__(self, role_data):
        self.role_data = role_data
        self.current_results = []
        self.executed = []
        self.inserts = []
        self.updates = []
        self.lastrowid = 71

    def execute(self, query, params=None):
        normalized = " ".join(query.split())
        self.executed.append((normalized, params))
        self.current_results = []

        if "SELECT farmer_id, dairy_id FROM farmers" in normalized:
            self.current_results = [{"farmer_id": 42, "dairy_id": 23}]
        elif "SELECT application_id FROM advance_applications" in normalized:
            self.current_results = []
        elif "FROM advance_applications aa" in normalized:
            self.current_results = [self.role_data["application"]]
        elif "SELECT payment_id FROM advance_application_payments" in normalized:
            self.current_results = (
                [{"payment_id": 90}] if self.role_data.get("duplicate") else []
            )
        elif normalized.startswith("INSERT INTO"):
            self.inserts.append((normalized, params))
        elif normalized.startswith("UPDATE advance_applications"):
            self.updates.append((normalized, params))

    def fetchone(self):
        return self.current_results[0] if self.current_results else None

    def fetchall(self):
        return self.current_results

    def close(self):
        pass


class FakeGlobalSettingsCursor:
    def __init__(self):
        self.query = None

    def execute(self, query, params=None):
        self.query = (" ".join(query.split()), params)

    def fetchone(self):
        return {
            "lookback_days": 45,
            "minimum_delivery_days": 12,
            "minimum_percentage": Decimal("30.00"),
            "minimum_days_multiplier": 20,
            "maximum_percentage": Decimal("60.00"),
        }


class FakeAdvanceConnection:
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


class FakeOperatorListCursor(FakeAdvanceCursor):
    def execute(self, query, params=None):
        normalized = " ".join(query.split())
        self.executed.append((normalized, params))
        if "FROM operators o" in normalized:
            self.current_results = [{
                "dairy_id": 23,
                "dairy_name": "North Dairy",
            }]
        else:
            self.current_results = []


class FakeAdminApplicationsCursor:
    def __init__(self):
        self.current_results = []
        self.executed = []
        self.application_query = None
        self.application_params = None

    def execute(self, query, params=None):
        normalized = " ".join(query.split())
        self.executed.append((normalized, params))
        self.current_results = []

        if "COUNT(DISTINCT CASE" in normalized:
            self.current_results = [
                {
                    "dairy_id": 23,
                    "dairy_name": "North Dairy",
                    "approved_farmer_count": 2,
                    "application_count": 3,
                },
                {
                    "dairy_id": 24,
                    "dairy_name": "South Dairy",
                    "approved_farmer_count": 0,
                    "application_count": 0,
                },
            ]
        elif "COUNT(*) AS pending_count" in normalized:
            self.current_results = [{"pending_count": 4}]
        elif normalized.startswith("SELECT aa.application_id"):
            self.application_query = normalized
            self.application_params = params

    def fetchone(self):
        return self.current_results[0] if self.current_results else None

    def fetchall(self):
        return self.current_results

    def close(self):
        pass


class FakeRecordAdvanceCursor:
    def __init__(self):
        self.current_results = []
        self.executed = []
        self.inserts = []
        self.lastrowid = 88

    def execute(self, query, params=None):
        normalized = " ".join(query.split())
        self.executed.append((normalized, params))
        self.current_results = []

        if "SELECT DISTINCT d.dairy_id, d.dairy_name" in normalized:
            self.current_results = [{
                "dairy_id": 23,
                "dairy_name": "North Dairy",
            }]
        elif "SELECT DISTINCT f.farmer_id" in normalized:
            self.current_results = [{
                "farmer_id": 42,
                "dairy_farmer_no": "N-42",
                "name": "Approved Farmer",
            }]
        elif "COUNT(*) AS pending_count" in normalized:
            self.current_results = [{"pending_count": 0}]
        elif normalized.startswith("INSERT INTO advances"):
            self.inserts.append((normalized, params))

    def fetchone(self):
        return self.current_results[0] if self.current_results else None

    def fetchall(self):
        return self.current_results

    def close(self):
        pass


class AdvanceWorkflowRouteTests(unittest.TestCase):
    def setUp(self):
        self.old_testing = application.app.config["TESTING"]
        application.app.config["TESTING"] = True

    def tearDown(self):
        application.app.config["TESTING"] = self.old_testing

    def make_client(self, role):
        client = application.app.test_client()
        with client.session_transaction() as session:
            session["_user_id"] = "7"
            session["_fresh"] = True
        return client

    def test_advance_settings_read_one_global_rule(self):
        cursor = FakeGlobalSettingsCursor()

        settings = application.get_advance_settings(cursor)

        self.assertIn("FROM advance_eligibility_settings", cursor.query[0])
        self.assertIn("WHERE settings_id = 1", cursor.query[0])
        self.assertNotIn("dairy_id", cursor.query[0])
        self.assertIsNone(cursor.query[1])
        self.assertEqual(settings["minimum_percentage"], Decimal("30.00"))
        self.assertEqual(settings["lookback_days"], 45)

    def test_administrator_updates_shared_advance_settings(self):
        cursor = FakeAdvanceCursor({})
        connection = FakeAdvanceConnection(cursor)

        with patch.object(
            application.login_manager,
            "_user_callback",
            return_value=application.User(7, "administrator", "administrator")
        ), patch.object(
            application, "get_connection", return_value=connection
        ), patch.object(application, "log_audit"):
            response = self.make_client("administrator").post(
                "/administrator/advance-settings",
                data={
                    "lookback_days": "30",
                    "minimum_delivery_days": "10",
                    "minimum_percentage": "30.00",
                    "minimum_days_multiplier": "15",
                    "maximum_percentage": "50.00",
                },
            )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(connection.committed)
        query, params = next(
            item for item in cursor.inserts
            if item[0].startswith("INSERT INTO advance_eligibility_settings")
        )
        self.assertIn("VALUES (1, %s", query)
        self.assertEqual(
            params,
            (30, 10, Decimal("30.00"), 15, Decimal("50.00"), 7)
        )
        self.assertFalse(any(
            "FROM dairies" in query for query, _ in cursor.executed
        ))

    def test_admin_dairy_filter_shows_approved_farmers_and_pending_badge(self):
        cursor = FakeAdminApplicationsCursor()
        connection = FakeAdvanceConnection(cursor)

        with patch.object(
            application.login_manager,
            "_user_callback",
            return_value=application.User(7, "administrator", "administrator")
        ), patch.object(
            application, "get_connection", return_value=connection
        ):
            response = self.make_client("administrator").get(
                "/administrator/advance-applications?dairy_id=23"
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn("COUNT(DISTINCT CASE", cursor.executed[0][0])
        self.assertIn(
            "aa.status IN ('Approved', 'Partially Paid', 'Paid')",
            cursor.application_query
        )
        self.assertEqual(cursor.application_params, (7, 23))
        self.assertIn(b"North Dairy (2)", response.data)
        self.assertNotIn(b"South Dairy", response.data)
        self.assertIn(b"Select a dairy", response.data)
        self.assertNotIn(b"All dairies with applications", response.data)
        self.assertNotIn(b"2 approved", response.data)
        self.assertIn(b"Approved advances", response.data)
        self.assertIn(b"nav-count-badge", response.data)
        self.assertLess(
            response.data.index(b'href="/administrator/advance-applications?status=Pending"'),
            response.data.index(b'href="/administrator/record-advance"')
        )
        self.assertIn(
            b'href="/administrator/advance-applications?status=Pending"',
            response.data
        )
        self.assertIn(b">4</span>", b"".join(response.data.split()))
        count_query, count_params = cursor.executed[-1]
        self.assertIn("d.created_by_user_id = %s", count_query)
        self.assertEqual(count_params, (7,))

    def test_admin_must_select_dairy_before_applications_are_loaded(self):
        cursor = FakeAdminApplicationsCursor()
        connection = FakeAdvanceConnection(cursor)

        with patch.object(
            application.login_manager,
            "_user_callback",
            return_value=application.User(7, "administrator", "administrator")
        ), patch.object(
            application, "get_connection", return_value=connection
        ):
            response = self.make_client("administrator").get(
                "/administrator/advance-applications?status=Pending"
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'<select name="dairy_id" required>', response.data)
        self.assertIn(b"Select a dairy", response.data)
        self.assertIn(b"North Dairy (2)", response.data)
        self.assertNotIn(b"South Dairy", response.data)
        self.assertNotIn(b"All dairies with applications", response.data)
        self.assertIn(b"Select a dairy to view advance applications.", response.data)
        self.assertIsNone(cursor.application_query)

    def test_record_advance_requires_dairy_and_lists_approved_dairies(self):
        cursor = FakeRecordAdvanceCursor()
        connection = FakeAdvanceConnection(cursor)

        with patch.object(
            application.login_manager,
            "_user_callback",
            return_value=application.User(7, "administrator", "administrator")
        ), patch.object(
            application, "get_connection", return_value=connection
        ):
            response = self.make_client("administrator").get(
                "/administrator/record-advance"
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b'<select id="advance-dairy" name="dairy_id" required>', response.data)
        self.assertIn(b"North Dairy", response.data)
        self.assertIn(b"Continue to Record Advance", response.data)
        self.assertNotIn(b'name="farmer_id"', response.data)
        dairy_query = cursor.executed[0][0]
        self.assertIn("aa.status IN ('Approved', 'Partially Paid')", dairy_query)

    def test_selected_dairy_shows_only_eligible_advance_farmers(self):
        cursor = FakeRecordAdvanceCursor()
        connection = FakeAdvanceConnection(cursor)

        with patch.object(
            application.login_manager,
            "_user_callback",
            return_value=application.User(7, "administrator", "administrator")
        ), patch.object(
            application, "get_connection", return_value=connection
        ):
            response = self.make_client("administrator").get(
                "/administrator/record-advance?dairy_id=23"
            )

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Approved Farmer", response.data)
        self.assertIn(b'name="farmer_id"', response.data)
        self.assertIn(b">Record Advance</button>", response.data)
        farmer_query = next(
            query for query, _ in cursor.executed
            if "SELECT DISTINCT f.farmer_id" in query
        )
        self.assertIn("aa.status IN ('Approved', 'Partially Paid')", farmer_query)

    def test_unavailable_dairy_get_does_not_show_unneeded_instruction(self):
        cursor = FakeRecordAdvanceCursor()
        connection = FakeAdvanceConnection(cursor)

        with patch.object(
            application.login_manager,
            "_user_callback",
            return_value=application.User(7, "administrator", "administrator")
        ), patch.object(
            application, "get_connection", return_value=connection
        ):
            response = self.make_client("administrator").get(
                "/administrator/record-advance?dairy_id=1"
            )

        self.assertEqual(response.status_code, 200)
        self.assertNotIn(
            b"Select a dairy with an approved advance application.",
            response.data
        )

    def test_record_advance_rejects_farmer_without_approved_application(self):
        cursor = FakeRecordAdvanceCursor()
        connection = FakeAdvanceConnection(cursor)

        with patch.object(
            application.login_manager,
            "_user_callback",
            return_value=application.User(7, "administrator", "administrator")
        ), patch.object(
            application, "get_connection", return_value=connection
        ):
            response = self.make_client("administrator").post(
                "/administrator/record-advance",
                data={
                    "dairy_id": "23",
                    "farmer_id": "99",
                    "advance_date": date.today().isoformat(),
                    "amount": "50.00",
                },
            )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(cursor.inserts)
        farmer_query = next(
            query for query, _ in cursor.executed
            if "SELECT DISTINCT f.farmer_id" in query
        )
        self.assertIn("aa.status IN ('Approved', 'Partially Paid')", farmer_query)

    def test_record_advance_succeeds_for_approved_farmer(self):
        cursor = FakeRecordAdvanceCursor()
        connection = FakeAdvanceConnection(cursor)

        with patch.object(
            application.login_manager,
            "_user_callback",
            return_value=application.User(7, "administrator", "administrator")
        ), patch.object(
            application, "get_connection", return_value=connection
        ), patch.object(
            application, "log_audit"
        ), patch.object(
            application, "notify_farmer_event"
        ):
            response = self.make_client("administrator").post(
                "/administrator/record-advance",
                data={
                    "dairy_id": "23",
                    "farmer_id": "42",
                    "advance_date": date.today().isoformat(),
                    "amount": "50.00",
                },
            )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(connection.committed)
        self.assertEqual(len(cursor.inserts), 1)
        self.assertEqual(cursor.inserts[0][1][0], 42)

    def test_admin_dairy_without_advance_requests_is_not_filterable(self):
        cursor = FakeAdminApplicationsCursor()
        connection = FakeAdvanceConnection(cursor)

        with patch.object(
            application.login_manager,
            "_user_callback",
            return_value=application.User(7, "administrator", "administrator")
        ), patch.object(
            application, "get_connection", return_value=connection
        ):
            response = self.make_client("administrator").get(
                "/administrator/advance-applications?dairy_id=24"
            )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(
            response.headers["Location"].endswith(
                "/administrator/advance-applications"
            )
        )
        self.assertNotIn("dairy_id", response.headers["Location"])

    def test_farmer_application_stores_requested_amount(self):
        cursor = FakeAdvanceCursor({})
        connection = FakeAdvanceConnection(cursor)
        eligibility = AdvanceEligibility(
            eligible=True,
            total_earnings=Decimal("30000.00"),
            average_daily_earnings=Decimal("1000.00"),
            minimum_amount=Decimal("7500.00"),
            maximum_amount=Decimal("15000.00"),
            reason=None,
        )
        eligibility_data = {
            "settings": {
                "lookback_days": 30,
                "minimum_delivery_days": 10,
                "minimum_percentage": Decimal("50.00"),
                "minimum_days_multiplier": 15,
                "maximum_percentage": Decimal("50.00"),
            },
            "period_start": date(2026, 1, 1),
            "period_end": date(2026, 1, 30),
            "delivery_days": 20,
            "outstanding_balance": Decimal("0.00"),
            "eligibility": eligibility,
        }

        with patch.object(
            application.login_manager,
            "_user_callback",
            return_value=application.User(7, "farmer", "farmer")
        ), patch.object(
            application, "get_logged_in_farmer_id", return_value=42
        ), patch.object(
            application, "get_connection", return_value=connection
        ), patch.object(
            application, "get_advance_eligibility",
            return_value=eligibility_data
        ), patch.object(
            application, "log_audit"
        ), patch.object(
            application,
            "create_advance_notification",
            return_value=(17, None)
        ), patch.object(application, "email_advance_notification"):
            response = self.make_client("farmer").post(
                "/farmer/advances/apply",
                data={
                    "requested_amount": "10000.00",
                    "accept_terms": "yes",
                },
            )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(connection.committed)
        insert = next(
            item for item in cursor.inserts
            if item[0].startswith("INSERT INTO advance_applications")
        )
        self.assertEqual(insert[1][-1], Decimal("10000.00"))

    def test_partial_payment_creates_only_actual_advance_amount(self):
        cursor = FakeAdvanceCursor({
            "application": {
                "application_id": 8,
                "farmer_id": 42,
                "status": "Approved",
                "approved_amount": Decimal("100.00"),
                "paid_amount": Decimal("0.00"),
            }
        })
        connection = FakeAdvanceConnection(cursor)
        token = "8e03978a-7d3d-4d32-9fe1-2e9307992198"

        with patch.object(
            application.login_manager,
            "_user_callback",
            return_value=application.User(7, "administrator", "administrator")
        ), patch.object(
            application, "get_connection", return_value=connection
        ), patch.object(
            application, "log_audit"
        ), patch.object(
            application,
            "create_advance_notification",
            return_value=(18, None)
        ), patch.object(application, "email_advance_notification"):
            response = self.make_client("administrator").post(
                "/administrator/advance-applications/8/payments",
                data={
                    "submission_token": token,
                    "payment_amount": "40.00",
                    "payment_date": date.today().isoformat(),
                    "payment_method": "Cash",
                    "reference_number": "CASH-40",
                },
            )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(connection.committed)
        advance_insert = next(
            item for item in cursor.inserts
            if item[0].startswith("INSERT INTO advances")
        )
        self.assertEqual(advance_insert[1][2], Decimal("40.00"))
        payment_insert = next(
            item for item in cursor.inserts
            if item[0].startswith("INSERT INTO advance_application_payments")
        )
        self.assertEqual(payment_insert[1][2], Decimal("40.00"))
        self.assertEqual(cursor.updates[0][1][1], "Partially Paid")

    def test_duplicate_payment_token_does_not_create_another_advance(self):
        cursor = FakeAdvanceCursor({
            "application": {
                "application_id": 8,
                "farmer_id": 42,
                "status": "Partially Paid",
                "approved_amount": Decimal("100.00"),
                "paid_amount": Decimal("40.00"),
            },
            "duplicate": True,
        })
        connection = FakeAdvanceConnection(cursor)
        token = "8e03978a-7d3d-4d32-9fe1-2e9307992198"

        with patch.object(
            application.login_manager,
            "_user_callback",
            return_value=application.User(7, "administrator", "administrator")
        ), patch.object(
            application, "get_connection", return_value=connection
        ):
            response = self.make_client("administrator").post(
                "/administrator/advance-applications/8/payments",
                data={
                    "submission_token": token,
                    "payment_amount": "40.00",
                    "payment_date": date.today().isoformat(),
                    "payment_method": "Cash",
                },
            )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(connection.rolled_back)
        self.assertFalse(any(
            query.startswith("INSERT INTO advances")
            for query, _ in cursor.inserts
        ))

    def test_payment_cannot_exceed_unpaid_approved_balance(self):
        cursor = FakeAdvanceCursor({
            "application": {
                "application_id": 8,
                "farmer_id": 42,
                "status": "Partially Paid",
                "approved_amount": Decimal("100.00"),
                "paid_amount": Decimal("40.00"),
            }
        })
        connection = FakeAdvanceConnection(cursor)
        token = "8e03978a-7d3d-4d32-9fe1-2e9307992198"

        with patch.object(
            application.login_manager,
            "_user_callback",
            return_value=application.User(7, "administrator", "administrator")
        ), patch.object(
            application, "get_connection", return_value=connection
        ):
            response = self.make_client("administrator").post(
                "/administrator/advance-applications/8/payments",
                data={
                    "submission_token": token,
                    "payment_amount": "60.01",
                    "payment_date": date.today().isoformat(),
                    "payment_method": "Cash",
                },
            )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(connection.rolled_back)
        self.assertFalse(cursor.inserts)

    def test_operator_cannot_record_advance_payment(self):
        with patch.object(
            application.login_manager,
            "_user_callback",
            return_value=application.User(9, "operator", "operator")
        ), patch.object(
            application,
            "get_connection",
            side_effect=AssertionError("operator must be rejected first")
        ):
            response = self.make_client("operator").post(
                "/administrator/advance-applications/8/payments",
                data={},
            )

        self.assertEqual(response.status_code, 403)

    def test_operator_application_list_uses_only_assigned_dairy(self):
        cursor = FakeOperatorListCursor({})
        connection = FakeAdvanceConnection(cursor)

        with patch.object(
            application.login_manager,
            "_user_callback",
            return_value=application.User(9, "operator", "operator")
        ), patch.object(
            application, "get_connection", return_value=connection
        ):
            response = self.make_client("operator").get(
                "/operator/advance-applications"
            )

        self.assertEqual(response.status_code, 200)
        query, params = cursor.executed[-1]
        self.assertIn("aa.dairy_id = %s", query)
        self.assertEqual(params, (23,))
        self.assertNotIn(b"Eligibility settings", response.data)


if __name__ == "__main__":
    unittest.main()

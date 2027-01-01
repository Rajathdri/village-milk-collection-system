import unittest
from datetime import date
from unittest.mock import patch

import app as application


class FakeFinalizationCursor:
    def __init__(self, period, remaining_drafts):
        self.period = period
        self.remaining_drafts = remaining_drafts
        self.current_results = []
        self.has_unread_result = False
        self.executed = []
        self.rowcount = 0
        self.closure_inserts = []

    def execute(self, query, params=None):
        if self.has_unread_result:
            raise AssertionError("A query result was not consumed.")

        normalized = " ".join(query.split())
        self.executed.append((normalized, params))
        self.current_results = []

        if "FOR UPDATE" in normalized and "FROM payment_statements ps" in normalized:
            self.current_results = [
                {
                    "statement_id": statement_id,
                    "status": "Draft",
                    "farmer_id": 100 + index,
                    "period_end": self.period[1],
                    "dairy_id": 23,
                }
                for index, statement_id in enumerate((101, 102))
            ]
        elif "FROM payments" in normalized:
            pass
        elif normalized.startswith("UPDATE payment_statements"):
            self.rowcount = len(params) - 1
        elif "SELECT DISTINCT ps.period_start" in normalized:
            self.current_results = [{
                "period_start": self.period[0],
                "period_end": self.period[1],
            }]
        elif "COUNT(*) AS draft_count" in normalized:
            self.current_results = [{
                "draft_count": self.remaining_drafts,
            }]
        elif normalized.startswith("INSERT INTO payment_period_closures"):
            self.closure_inserts.append((normalized, params))
        elif "SELECT ps.statement_id, ps.farmer_id" in normalized:
            pass

        if self.current_results:
            self.has_unread_result = True

    def fetchone(self):
        self.has_unread_result = False
        return self.current_results[0] if self.current_results else None

    def fetchall(self):
        self.has_unread_result = False
        return self.current_results

    def close(self):
        pass


class FakeFinalizationConnection:
    def __init__(self, cursor):
        self.fake_cursor = cursor
        self.commits = 0
        self.rollbacks = 0

    def cursor(self, dictionary=False):
        return self.fake_cursor

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        pass


class FakeOpenDairyCursor:
    def __init__(self):
        self.current_results = []
        self.query = ""

    def execute(self, query, params=None):
        self.query = " ".join(query.split())
        self.current_results = [{
            "dairy_id": 23,
            "dairy_name": "Open Dairy",
            "dairy_code": "OPEN-23",
        }]

    def fetchall(self):
        return self.current_results

    def close(self):
        pass


class PaymentStatementFinalizationTests(unittest.TestCase):
    def setUp(self):
        self.old_testing = application.app.config["TESTING"]
        application.app.config["TESTING"] = True

    def tearDown(self):
        application.app.config["TESTING"] = self.old_testing

    def test_finalizing_last_drafts_records_period_closure(self):
        period = application.latest_completed_period(date.today())
        cursor = FakeFinalizationCursor(period, remaining_drafts=0)
        connection = FakeFinalizationConnection(cursor)

        with patch.object(
            application.login_manager,
            "_user_callback",
            return_value=application.User(7, "administrator", "administrator")
        ), patch.object(
            application,
            "get_connection",
            return_value=connection
        ), patch.object(
            application,
            "log_audit"
        ):
            client = application.app.test_client()
            with client.session_transaction() as session:
                session["_user_id"] = "7"
                session["_fresh"] = True

            response = client.post(
                "/review-payment-statements",
                data={
                    "bulk_action": "finalize_selected",
                    "dairy_id": "23",
                    "statement_ids": ["101", "102"],
                },
            )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(connection.rollbacks, 0)
        self.assertEqual(connection.commits, 2)
        self.assertEqual(len(cursor.closure_inserts), 1)
        self.assertEqual(
            cursor.closure_inserts[0][1],
            (23, period[0], period[1], 7)
        )
        self.assertFalse(cursor.has_unread_result)

    def test_period_remains_open_while_draft_statements_exist(self):
        period = application.latest_completed_period(date.today())
        cursor = FakeFinalizationCursor(period, remaining_drafts=1)

        application.close_finalized_periods(
            cursor, [101, 102], dairy_id=23, secretary_id=7
        )

        self.assertFalse(cursor.closure_inserts)
        self.assertFalse(cursor.has_unread_result)

    def test_dairy_picker_only_loads_dairies_with_open_drafts(self):
        cursor = FakeOpenDairyCursor()
        connection = FakeFinalizationConnection(cursor)

        with patch.object(
            application.login_manager,
            "_user_callback",
            return_value=application.User(7, "administrator", "administrator")
        ), patch.object(
            application,
            "get_connection",
            return_value=connection
        ), patch.object(
            application,
            "get_pending_advance_application_count",
            return_value=0
        ):
            client = application.app.test_client()
            with client.session_transaction() as session:
                session["_user_id"] = "7"
                session["_fresh"] = True

            response = client.get("/review-payment-statements")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Open Dairy", response.data)
        self.assertIn("ps.status = 'Draft'", cursor.query)
        self.assertIn("ppc.dairy_id IS NULL", cursor.query)


if __name__ == "__main__":
    unittest.main()

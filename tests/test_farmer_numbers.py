import unittest

from farmer_numbers import next_dairy_farmer_number


class FakeCursor:
    def __init__(self, row):
        self.row = row
        self.query = None
        self.params = None

    def execute(self, query, params):
        self.query = query
        self.params = params

    def fetchone(self):
        return self.row


class DairyFarmerNumberTests(unittest.TestCase):
    def test_first_farmer_in_a_dairy_gets_number_one(self):
        cursor = FakeCursor(None)

        number = next_dairy_farmer_number(cursor, 42)
        other_dairy_number = next_dairy_farmer_number(
            FakeCursor(None),
            99,
        )

        self.assertEqual(number, 1)
        self.assertEqual(other_dairy_number, 1)
        self.assertEqual(cursor.params, (42,))
        self.assertIn("FOR UPDATE", cursor.query.upper())

    def test_existing_farmer_numbers_increment_for_both_cursor_rows(self):
        for row in ({"dairy_farmer_no": 7}, (7,)):
            with self.subTest(row=row):
                self.assertEqual(
                    next_dairy_farmer_number(FakeCursor(row), 42),
                    8,
                )


if __name__ == "__main__":
    unittest.main()

from getpass import getpass
from werkzeug.security import generate_password_hash
from database import get_connection
from farmer_numbers import next_dairy_farmer_number

username = input("Enter Farmer username: ").strip()
password = getpass("Create Farmer password: ")

name = input("Enter Farmer name: ").strip()
village = input("Enter village: ").strip()
phone = input("Enter phone number: ")
dairy_id_text = input("Enter the farmer's Dairy ID: ").strip()

def letters_and_spaces_only(value):
    return (
        bool(value)
        and any(character.isalpha() for character in value)
        and all(character.isalpha() or character == " " for character in value)
    )


if (
    not username
    or len(password) < 8
    or not name
    or not village
    or not phone
    or not dairy_id_text.isdigit()
):
    print("Please enter all details. Password must be at least 8 characters.")
elif not username.isalpha():
    print("Farmer username must contain letters only; numbers are not allowed.")
elif not letters_and_spaces_only(name) or not letters_and_spaces_only(village):
    print(
        "Farmer name and village must contain letters and spaces only; "
        "numbers are not allowed."
    )

else:
    connection = get_connection()

    if connection:
        cursor = connection.cursor()

        try:
            connection.start_transaction()
            dairy_id = int(dairy_id_text)

            cursor.execute(
                "SELECT dairy_id FROM dairies WHERE dairy_id = %s FOR UPDATE",
                (dairy_id,)
            )
            if cursor.fetchone() is None:
                raise ValueError("The selected dairy does not exist.")

            dairy_farmer_no = next_dairy_farmer_number(cursor, dairy_id)

            password_hash = generate_password_hash(password)

            cursor.execute(
                """
                INSERT INTO users (username, password_hash, role)
                VALUES (%s, %s, %s)
                """,
                (username, password_hash, "farmer")
            )

            user_id = cursor.lastrowid

            cursor.execute(
                """
                INSERT INTO farmers
                    (user_id, dairy_farmer_no, name, village, phone, dairy_id)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (user_id, dairy_farmer_no, name, village, phone, dairy_id)
            )

            connection.commit()
            print(
                "Farmer account created successfully! "
                "Farmer ID in this dairy: {}".format(dairy_farmer_no)
            )

        except Exception as error:
            connection.rollback()
            print("Account creation failed:", error)

        finally:
            cursor.close()
            connection.close()
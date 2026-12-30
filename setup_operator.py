from getpass import getpass
from werkzeug.security import generate_password_hash
from database import get_connection

username = input("Enter Operator username: ").strip()
password = getpass("Create Operator password: ")

if not username.isalpha() or len(password) < 8:
    print(
        "Username must contain letters only, and password must be at least "
        "8 characters."
    )
else:
    connection = get_connection()

    if connection:
        cursor = connection.cursor()

        try:
            password_hash = generate_password_hash(password)

            cursor.execute(
                """
                INSERT INTO users (username, password_hash, role)
                VALUES (%s, %s, %s)
                """,
                (username, password_hash, "operator")
            )

            connection.commit()
            print("Operator account created successfully!")

        except Exception as error:
            connection.rollback()
            print("Account creation failed:", error)

        finally:
            cursor.close()
            connection.close()
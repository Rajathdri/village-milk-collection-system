from database import get_connection

db = get_connection()

if db:
    print("Village Milk System Database Ready!")

    db.close()
else:
    print("Database Connection Failed!")
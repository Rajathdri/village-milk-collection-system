import os

from dotenv import load_dotenv

load_dotenv()

DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "Appu@2004",
    "database": "village_milk_system"
}

for key in DB_CONFIG:
    environment_variable = f"MYSQL_{key.upper()}"
    if environment_variable in os.environ:
        DB_CONFIG[key] = os.environ[environment_variable]

if "MYSQL_PORT" in os.environ:
    DB_CONFIG["port"] = int(os.environ["MYSQL_PORT"])
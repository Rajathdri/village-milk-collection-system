import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent
load_dotenv(PROJECT_ROOT / ".env")

DB_CONFIG = {
    "host": os.getenv(
        "MYSQL_HOST",
        "gateway01.ap-northeast-1.prod.aws.tidbcloud.com"
    ),
    "port": int(os.getenv("MYSQL_PORT", "4000")),
    "user": os.getenv(
        "MYSQL_USER",
        "4YbQf4cJPMSQMEH.root"
    ),
    "password": os.getenv("MYSQL_PASSWORD", ""),
    "database": os.getenv("MYSQL_DATABASE", "village_milk_system"),
    "ssl_disabled": False,
    "ssl_verify_cert": os.getenv(
        "MYSQL_SSL_VERIFY_CERT",
        "false"
    ).lower() == "true"
}

mysql_ssl_ca = os.getenv("MYSQL_SSL_CA", "").strip()
if mysql_ssl_ca:
    DB_CONFIG["ssl_ca"] = mysql_ssl_ca
from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    jsonify,
    session,
    send_file
)
from flask_login import (
    LoginManager,
    UserMixin,
    login_user,
    current_user,
    login_required,
    logout_user
)
from werkzeug.security import (
    check_password_hash,
    generate_password_hash
)
from database import get_connection
from farmer_numbers import next_dairy_farmer_number
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from datetime import date, timedelta, datetime
import calendar
import base64
import hashlib
import hmac
import os
import re
import uuid
import secrets
from io import BytesIO
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import mysql.connector
from payment_periods import (
    get_payment_period,
    latest_completed_period,
    parse_payment_period,
    period_is_complete,
    periods_overlap
)
from reportlab.lib.pagesizes import A4
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle
)
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from flask import jsonify
from flask import redirect, url_for
from flask_login import logout_user, login_required
import smtplib
from email.message import EmailMessage
from dotenv import load_dotenv
load_dotenv()
# --------------------------------------------------
# FLASK CONFIGURATION
# --------------------------------------------------

app = Flask(__name__)
secret_key = os.getenv("FLASK_SECRET_KEY")
if not secret_key:
    if os.getenv("VERCEL"):
        raise RuntimeError("Set the FLASK_SECRET_KEY environment variable in Vercel.")
    secret_key = "change-this-to-a-long-random-secret"
app.config["SECRET_KEY"] = secret_key


# --------------------------------------------------
# INDIAN DATE FORMAT: DD/MM/YYYY
# --------------------------------------------------

def format_indian_date(value):

    if value is None:
        return ""

    if isinstance(value, (date, datetime)):
        return value.strftime("%d/%m/%Y")

    value = str(value).strip()

    try:
        return date.fromisoformat(value[:10]).strftime("%d/%m/%Y")
    except ValueError:
        pass

    for date_format in ("%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(
                value[:10], date_format
            ).strftime("%d/%m/%Y")
        except ValueError:
            continue

    return value


def get_active_payment_period(cursor, dairy_id, reference_date=None):
    candidate = get_payment_period(reference_date or date.today())
    cursor.execute("""
        SELECT period_start, period_end
        FROM payment_period_closures
        WHERE dairy_id = %s
          AND period_end >= %s
        ORDER BY period_start
    """, (dairy_id, candidate[0]))
    closed_periods = {
        (row["period_start"], row["period_end"])
        for row in cursor.fetchall()
    }

    while candidate in closed_periods:
        candidate = get_payment_period(candidate[1] + timedelta(days=1))

    return candidate


def close_finalized_periods(cursor, statement_ids, dairy_id, secretary_id):
    placeholders = ",".join(["%s"] * len(statement_ids))
    cursor.execute(f"""
        SELECT DISTINCT ps.period_start, ps.period_end
        FROM payment_statements ps
        WHERE ps.statement_id IN ({placeholders})
    """, tuple(statement_ids))
    periods = cursor.fetchall()

    for period in periods:
        cursor.execute("""
            SELECT COUNT(*) AS draft_count
            FROM payment_statements ps
            JOIN farmers f ON ps.farmer_id = f.farmer_id
            WHERE f.dairy_id = %s
              AND ps.period_start = %s
              AND ps.period_end = %s
              AND ps.status = 'Draft'
        """, (
            dairy_id,
            period["period_start"],
            period["period_end"]
        ))
        if cursor.fetchone()["draft_count"] == 0:
            cursor.execute("""
                INSERT INTO payment_period_closures
                    (dairy_id, period_start, period_end, closed_by)
                VALUES (%s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    closed_at = payment_period_closures.closed_at
            """, (
                dairy_id,
                period["period_start"],
                period["period_end"],
                secretary_id
            ))


def build_daily_collection_trend(rows, today, days=7):
    rows_by_date = {
        row["delivery_date"]: row
        for row in rows
    }
    trend = []

    for offset in range(days - 1, -1, -1):
        trend_date = today - timedelta(days=offset)
        row = rows_by_date.get(trend_date, {})
        morning = float(row.get("morning_litres", 0) or 0)
        evening = float(row.get("evening_litres", 0) or 0)
        trend.append({
            "date": trend_date.isoformat(),
            "label": trend_date.strftime("%d %b" if days > 7 else "%a"),
            "morning_litres": morning,
            "evening_litres": evening,
            "total_litres": morning + evening
        })

    max_litres = max(
        [item["total_litres"] for item in trend] or [0]
    )
    return trend, max_litres


app.add_template_filter(format_indian_date, "indian_date")


login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "home"


# --------------------------------------------------
# USER MODEL
# --------------------------------------------------

class User(UserMixin):

    def __init__(self, user_id, username, role):
        self.id = user_id
        self.username = username
        self.role = role



@login_manager.user_loader
def load_user(user_id):

    connection = get_connection()

    if connection is None:
        return None

    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT user_id, username, role, is_active
            FROM users
            WHERE user_id = %s
        """, (user_id,))

        user = cursor.fetchone()

        if user and user["is_active"]:
            return User(
                user["user_id"],
                user["username"],
                user["role"]
            )

        return None

    finally:
        cursor.close()
        connection.close()


# --------------------------------------------------
# GET LOGGED-IN FARMER ID
# --------------------------------------------------

def get_logged_in_farmer_id():

    connection = get_connection()

    if connection is None:
        return None

    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT farmer_id
            FROM farmers
            WHERE user_id = %s
        """, (current_user.id,))

        farmer = cursor.fetchone()

        return farmer["farmer_id"] if farmer else None

    finally:
        cursor.close()
        connection.close()


# --------------------------------------------------
# HOME PAGE
# --------------------------------------------------

@app.route("/")
def home():
    return render_template("login_options.html")


def is_letters_only(value, allow_spaces=False):
    if not value or not any(character.isalpha() for character in value):
        return False

    return all(
        character.isalpha() or (allow_spaces and character == " ")
        for character in value
    )


USERNAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
PERSON_NAME_PATTERN = re.compile(r"^[A-Za-z ]+$")
FARMER_ADDRESS_PATTERN = re.compile(r"^[\w ,.'/#()&-]+$")
USERNAME_VALIDATION_MESSAGE = (
    "Invalid username! Use lowercase letters, numbers, and underscores only, "
    "beginning with a lowercase letter."
)
USERNAME_DUPLICATE_MESSAGE = (
    "Username already exists! Please choose another username."
)
FARMER_NAME_VALIDATION_MESSAGE = (
    "Invalid farmer name! Please use letters and spaces only."
)
DAIRY_NAME_VALIDATION_MESSAGE = (
    "Dairy name must contain English letters and spaces only."
)
DAIRY_NAME_DUPLICATE_MESSAGE = (
    "A dairy with this name already exists. Please choose another name."
)


# --------------------------------------------------
# COMMON LOGIN FUNCTION
# --------------------------------------------------

def role_login(expected_role, template):

    if request.method == "POST":
        

        username = request.form.get("username", "")
        password = request.form.get("password", "")

        if not USERNAME_PATTERN.fullmatch(username):
            flash(USERNAME_VALIDATION_MESSAGE)
            return render_template(template)

        connection = get_connection()

        if connection is None:
            flash("Database connection failed.")
            return render_template(template)

        cursor = connection.cursor(dictionary=True)

        try:
            cursor.execute("""
                SELECT user_id, username, password_hash,
                       role, is_active
                FROM users
                WHERE BINARY username = BINARY %s
            """, (username,))

            user = cursor.fetchone()

            if (
                user
                and user["is_active"]
                and user["role"] == expected_role
                and check_password_hash(user["password_hash"], password)
            ):

                login_user(
                    User(
                        user["user_id"],
                        user["username"],
                        user["role"]
                    )
                )

                if expected_role == "operator":
                    return redirect(url_for("operator_dashboard"))

                elif expected_role == "farmer":
                    return redirect(url_for("farmer_dashboard"))

                elif expected_role == "secretary":
                    return redirect(url_for("secretary_dashboard"))

            else:
                flash("Invalid username or password.")

        finally:
            cursor.close()
            connection.close()

    return render_template(template)

# =========================================================
# BREVO EMAIL OTP - LOGIN
# =========================================================

def hash_login_email_otp(user_id, otp):
    secret_key = app.secret_key

    if not secret_key:
        raise RuntimeError("Flask SECRET_KEY is not configured.")

    otp_value = f"login:{user_id}:{otp}".encode("utf-8")

    return hmac.new(
        str(secret_key).encode("utf-8"),
        otp_value,
        hashlib.sha256
    ).hexdigest()



def send_login_email_otp(receiver_email, otp):

    # Read Brevo SMTP configuration
    smtp_server = os.getenv("BREVO_SMTP_SERVER")
    smtp_port = int(os.getenv("BREVO_SMTP_PORT", "587"))
    smtp_login = os.getenv("BREVO_SMTP_LOGIN")
    smtp_key = os.getenv("BREVO_SMTP_KEY")
    sender_email = os.getenv("BREVO_SENDER_EMAIL")

    # Validate SMTP configuration
    if not all([
        smtp_server,
        smtp_login,
        smtp_key,
        sender_email
    ]):
        raise RuntimeError(
            "Brevo SMTP configuration is incomplete. "
            "Check your .env file."
        )

    # Validate recipient email
    if not receiver_email or "@" not in receiver_email:
        raise ValueError(
            "Invalid or missing recipient email address."
        )

    try:
        message = EmailMessage()

        message["Subject"] = "Village Milk Collection - Password Reset OTP"
        message["From"] = sender_email
        message["To"] = receiver_email

        message.set_content(f"""
Hello,

Your Village Milk Collection System password reset OTP is: {otp}

This OTP is valid for 5 minutes.

Please do not share this code with anyone.

If you did not request a password reset, please ignore this email.

Thank you,
Village Milk Collection System
""")

        # Connect to Brevo SMTP
        with smtplib.SMTP(
            smtp_server,
            smtp_port,
            timeout=20
        ) as server:

            server.ehlo()
            server.starttls()
            server.ehlo()

            server.login(
                smtp_login,
                smtp_key
            )

            server.send_message(message)

        print("OTP email sent successfully.")

    except Exception as error:
        print("OTP EMAIL ERROR:", repr(error))
        raise

# =========================================================
# COMMON ROLE LOGIN
# =========================================================



def role_login(expected_role, template):

    if request.method == "POST":

        username = request.form.get("username", "")
        password = request.form.get("password", "")

        if not USERNAME_PATTERN.fullmatch(username):
            flash(USERNAME_VALIDATION_MESSAGE, "error")
            return render_template(template)

        connection = get_connection()

        if connection is None:
            flash("Database connection failed.", "error")
            return render_template(template)

        cursor = connection.cursor(dictionary=True)

        try:
            # CHECK USER LOGIN DETAILS
            cursor.execute("""
                SELECT user_id, username, password_hash,
                       role, is_active
                FROM users
                WHERE BINARY username = BINARY %s
                LIMIT 1
            """, (username,))

            user = cursor.fetchone()

            if not (
                user
                and user["is_active"]
                and user["role"] == expected_role
                and check_password_hash(
                    user["password_hash"], password
                )
            ):
                flash("Invalid username or password.", "error")
                return render_template(template)

            # SECRETARY LOGIN
            if expected_role == "secretary":
                login_user(
                    User(
                        user["user_id"],
                        user["username"],
                        user["role"]
                    )
                )

                return redirect(url_for("secretary_dashboard"))

            # OPERATOR AND FARMER DIRECT LOGIN
            if expected_role in ("operator", "farmer"):

                login_user(
                    User(
                        user["user_id"],
                        user["username"],
                        user["role"]
                    )
                )

                if expected_role == "operator":
                    return redirect(url_for("operator_dashboard"))

                return redirect(url_for("farmer_dashboard"))

            flash("Invalid login role.", "error")
            return render_template(template)

        except Exception:
            app.logger.exception("Login failed.")
            flash("Unable to process login. Please try again.", "error")
            return render_template(template)

        finally:
            cursor.close()
            connection.close()

    return render_template(template)


# =========================================================
# VERIFY LOGIN EMAIL OTP
# =========================================================

@app.route("/verify-login-email-otp", methods=["GET", "POST"])
def verify_login_email_otp():

    user_id = session.get("login_otp_user_id")
    expected_role = session.get("login_otp_role")

    if not user_id or expected_role not in ("operator", "farmer"):
        session.pop("login_otp_user_id", None)
        session.pop("login_otp_role", None)

        flash("Please login again.", "error")
        return redirect(url_for("home"))

    if request.method == "GET":
        return render_template("login_email_otp.html")

    otp = request.form.get("otp", "").strip()

    if not re.fullmatch(r"\d{6}", otp):
        flash("Please enter a valid 6-digit OTP.", "error")
        return render_template("login_email_otp.html")

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.", "error")
        return render_template("login_email_otp.html")

    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT l.otp_hash,
                   l.expires_at,
                   l.attempts,
                   u.user_id,
                   u.username,
                   u.role,
                   u.is_active
            FROM login_email_otps l
            JOIN users u ON u.user_id = l.user_id
            WHERE l.user_id = %s
            FOR UPDATE
        """, (user_id,))

        record = cursor.fetchone()

        if not record or not record["is_active"]:
            connection.rollback()
            session.pop("login_otp_user_id", None)
            session.pop("login_otp_role", None)

            flash("OTP expired. Please login again.", "error")
            return redirect(url_for(
                "operator_login"
                if expected_role == "operator"
                else "farmer_login"
            ))

        if record["role"] != expected_role:
            connection.rollback()
            session.pop("login_otp_user_id", None)
            session.pop("login_otp_role", None)

            flash("Invalid login session.", "error")
            return redirect(url_for("home"))

        if record["attempts"] >= 5:
            cursor.execute("""
                DELETE FROM login_email_otps
                WHERE user_id = %s
            """, (user_id,))

            connection.commit()

            session.pop("login_otp_user_id", None)
            session.pop("login_otp_role", None)

            flash(
                "Too many incorrect OTP attempts. Please login again.",
                "error"
            )

            return redirect(url_for(
                "operator_login"
                if expected_role == "operator"
                else "farmer_login"
            ))

        if record["expires_at"] <= datetime.now():
            cursor.execute("""
                DELETE FROM login_email_otps
                WHERE user_id = %s
            """, (user_id,))

            connection.commit()

            session.pop("login_otp_user_id", None)
            session.pop("login_otp_role", None)

            flash("OTP expired. Please login again.", "error")

            return redirect(url_for(
                "operator_login"
                if expected_role == "operator"
                else "farmer_login"
            ))

        expected_hash = hash_login_email_otp(user_id, otp)

        if not hmac.compare_digest(
            record["otp_hash"],
            expected_hash
        ):
            cursor.execute("""
                UPDATE login_email_otps
                SET attempts = attempts + 1
                WHERE user_id = %s
            """, (user_id,))

            connection.commit()

            flash("Incorrect OTP. Please try again.", "error")
            return render_template("login_email_otp.html")

        # OTP CORRECT - DELETE IT
        cursor.execute("""
            DELETE FROM login_email_otps
            WHERE user_id = %s
        """, (user_id,))

        connection.commit()

        verified_user = User(
            record["user_id"],
            record["username"],
            record["role"]
        )

    except Exception:
        connection.rollback()
        app.logger.exception("Login OTP verification failed.")

        flash("Unable to verify OTP. Please try again.", "error")
        return render_template("login_email_otp.html")

    finally:
        cursor.close()
        connection.close()

    # COMPLETE LOGIN ONLY AFTER OTP VERIFICATION
    session.pop("login_otp_user_id", None)
    session.pop("login_otp_role", None)

    login_user(verified_user)

    if expected_role == "operator":
        return redirect(url_for("operator_dashboard"))

    return redirect(url_for("farmer_dashboard"))



# =========================================================
# FARMER PASSWORD RECOVERY OTP HASH
# Uses existing Brevo OTP hashing helper
# =========================================================

def hash_farmer_reset_otp(user_id, otp):
    return hash_login_email_otp(user_id, otp)


# --------------------------------------------------
# LOGIN ROUTES
# --------------------------------------------------

@app.route("/operator-login", methods=["GET", "POST"])
def operator_login():
    return role_login("operator", "operator_login.html")


@app.route("/farmer-login", methods=["GET", "POST"])
def farmer_login():
    return role_login("farmer", "farmer_login.html")


# =========================================================
# FARMER FORGOT PASSWORD - BREVO EMAIL OTP
# =========================================================


@app.route("/farmer/forgot-password", methods=["GET", "POST"])
def farmer_forgot_password():

    # Display forgot password page
    if request.method == "GET":
        return render_template("farmer_forgot_password.html")

    lookup_method = request.form.get("lookup_method", "username")
    username = request.form.get("username", "").strip()
    phone = None

    # Validate username
    if lookup_method == "username":

        if not is_letters_only(username):
            flash("Please enter a valid farmer username.", "error")
            return redirect(url_for("farmer_forgot_password"))

    # Validate mobile number
    elif lookup_method == "mobile":

        country_code = request.form.get("country_code", "").strip()
        mobile = request.form.get("mobile", "").strip()

        country_lengths = {
            "+91": 10,
            "+1": 10,
            "+44": 10,
            "+61": 9,
            "+971": 9
        }

        expected_length = country_lengths.get(country_code)

        if (
            expected_length is None
            or not mobile.isdigit()
            or len(mobile) != expected_length
        ):
            flash(
                "Please enter a valid registered mobile number.",
                "error"
            )
            return redirect(url_for("farmer_forgot_password"))

        phone = country_code + mobile

    else:
        flash("Choose username or registered mobile number.", "error")
        return redirect(url_for("farmer_forgot_password"))

    # Clear previous recovery session
    session.pop("farmer_recovery_user_id", None)
    session.pop("farmer_recovery_pending", None)

    # Check Brevo configuration
    if not all([
        os.environ.get("BREVO_SMTP_SERVER"),
        os.environ.get("BREVO_SMTP_LOGIN"),
        os.environ.get("BREVO_SMTP_KEY"),
        os.environ.get("BREVO_SENDER_EMAIL")
    ]):
        flash(
            "Email settings are incomplete. Please try again later.",
            "error"
        )
        return redirect(url_for("farmer_forgot_password"))

    connection = get_connection()

    if connection is None:
        flash(
            "Password recovery is temporarily unavailable.",
            "error"
        )
        return redirect(url_for("farmer_forgot_password"))

    cursor = connection.cursor(dictionary=True)

    user = None
    otp = None
    otp_hash = None
    receiver_email = None

    try:

        # Find farmer account
        if lookup_method == "username":

            cursor.execute("""
                SELECT
                    u.user_id,
                    u.username,
                    f.email
                FROM users u
                JOIN farmers f
                    ON f.user_id = u.user_id
                WHERE u.username = %s
                  AND u.role = 'farmer'
                  AND u.is_active = 1
                LIMIT 1
            """, (username,))

        else:

            cursor.execute("""
                SELECT
                    u.user_id,
                    u.username,
                    f.email
                FROM users u
                JOIN farmers f
                    ON f.user_id = u.user_id
                WHERE f.phone = %s
                  AND u.role = 'farmer'
                  AND u.is_active = 1
                LIMIT 1
            """, (phone,))

        user = cursor.fetchone()

        if user:

            receiver_email = (user.get("email") or "").strip()

            if not receiver_email:
                flash(
                    "No registered email address is available "
                    "for this farmer. Please contact the operator.",
                    "error"
                )
                return redirect(url_for("farmer_forgot_password"))

            # Check resend cooldown
            cursor.execute("""
                SELECT user_id
                FROM farmer_password_resets
                WHERE user_id = %s
                  AND created_at > DATE_SUB(NOW(), INTERVAL 60 SECOND)
            """, (user["user_id"],))

            recent_request = cursor.fetchone()

            if recent_request:
                flash(
                    "Please wait 60 seconds before requesting another OTP.",
                    "error"
                )
                return redirect(url_for("farmer_forgot_password"))

            # Generate OTP
            otp = f"{secrets.randbelow(1000000):06d}"

            otp_hash = hash_farmer_reset_otp(
                user["user_id"],
                otp
            )

            cursor.execute("""
                INSERT INTO farmer_password_resets
                    (user_id, otp_hash, expires_at, attempts)
                VALUES (
                    %s,
                    %s,
                    DATE_ADD(NOW(), INTERVAL 5 MINUTE),
                    0
                )
                ON DUPLICATE KEY UPDATE
                    otp_hash = %s,
                    expires_at = DATE_ADD(NOW(), INTERVAL 5 MINUTE),
                    attempts = 0,
                    created_at = NOW()
            """, (
                user["user_id"],
                otp_hash,
                otp_hash
            ))

            connection.commit()

    except Exception:

        connection.rollback()

        app.logger.exception(
            "Error creating farmer password reset OTP."
        )

        flash(
            "Password recovery is temporarily unavailable.",
            "error"
        )

        return redirect(url_for("farmer_forgot_password"))

    finally:
        cursor.close()
        connection.close()

    # Send email
    if user:

        try:

            send_login_email_otp(receiver_email, otp)

        except Exception:

            app.logger.exception(
                "Unable to send farmer password reset email OTP."
            )

            # Remove OTP if email sending failed
            cleanup_connection = get_connection()

            if cleanup_connection is not None:

                cleanup_cursor = cleanup_connection.cursor()

                try:

                    cleanup_cursor.execute("""
                        DELETE FROM farmer_password_resets
                        WHERE user_id = %s
                          AND otp_hash = %s
                    """, (
                        user["user_id"],
                        otp_hash
                    ))

                    cleanup_connection.commit()

                except Exception:

                    cleanup_connection.rollback()

                    app.logger.exception(
                        "Unable to remove unsent farmer OTP."
                    )

                finally:
                    cleanup_cursor.close()
                    cleanup_connection.close()

            flash(
                "The verification email could not be sent. "
                "Please try again later.",
                "error"
            )

            return redirect(url_for("farmer_forgot_password"))

        # Store recovery session
        session["farmer_recovery_user_id"] = user["user_id"]
        session["farmer_recovery_pending"] = True

    flash(
        "If an active farmer account matches those details, "
        "a verification code has been sent to its registered email."
    )

    # Open separate OTP reset page
    if user:
        return redirect(url_for("farmer_reset_password"))

    return redirect(url_for("farmer_forgot_password"))


# =========================================================
# FARMER RESET PASSWORD
# =========================================================

@app.route("/farmer/reset-password", methods=["GET", "POST"])
def farmer_reset_password():

    user_id = session.get("farmer_recovery_user_id")

    # Check recovery session
    if not user_id or not session.get("farmer_recovery_pending"):

        flash(
            "Please request a new verification code.",
            "error"
        )

        return redirect(url_for("farmer_forgot_password"))

    # Display reset password page
    if request.method == "GET":
        return render_template("farmer_reset_password.html")

    otp = request.form.get("otp", "").strip()
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    # Validate OTP format
    if not re.fullmatch(r"\d{6}", otp):

        flash(
            "Enter the 6-digit verification code.",
            "error"
        )

        return render_template("farmer_reset_password.html")

    # Validate password
    if len(new_password) < 8:

        flash(
            "Password must contain at least 8 characters.",
            "error"
        )

        return render_template("farmer_reset_password.html")

    if new_password != confirm_password:

        flash(
            "Passwords do not match.",
            "error"
        )

        return render_template("farmer_reset_password.html")

    connection = get_connection()

    if connection is None:

        flash(
            "Password recovery is temporarily unavailable.",
            "error"
        )

        return render_template("farmer_reset_password.html")

    cursor = connection.cursor(dictionary=True)

    try:

        # Lock OTP record while verifying
        connection.start_transaction()

        cursor.execute("""
            SELECT
                r.otp_hash,
                r.attempts,
                u.username
            FROM farmer_password_resets r
            JOIN users u
                ON u.user_id = r.user_id
            WHERE r.user_id = %s
              AND r.expires_at > NOW()
              AND u.role = 'farmer'
              AND u.is_active = 1
            FOR UPDATE
        """, (user_id,))

        reset = cursor.fetchone()

        # Check expiry and attempts
        if not reset or reset["attempts"] >= 5:

            cursor.execute("""
                DELETE FROM farmer_password_resets
                WHERE user_id = %s
            """, (user_id,))

            connection.commit()

            session.pop("farmer_recovery_user_id", None)
            session.pop("farmer_recovery_pending", None)

            flash(
                "The OTP has expired or the maximum attempts "
                "have been reached. Please request a new code.",
                "error"
            )

            return redirect(url_for("farmer_forgot_password"))

        # Verify OTP
        expected_hash = hash_farmer_reset_otp(user_id, otp)

        if not hmac.compare_digest(reset["otp_hash"], expected_hash):

            cursor.execute("""
                UPDATE farmer_password_resets
                SET attempts = attempts + 1
                WHERE user_id = %s
            """, (user_id,))

            new_attempts = reset["attempts"] + 1

            if new_attempts >= 5:

                cursor.execute("""
                    DELETE FROM farmer_password_resets
                    WHERE user_id = %s
                """, (user_id,))

            connection.commit()

            if new_attempts >= 5:

                session.pop("farmer_recovery_user_id", None)
                session.pop("farmer_recovery_pending", None)

                flash(
                    "Maximum OTP attempts reached. "
                    "Please request a new verification code.",
                    "error"
                )

                return redirect(url_for("farmer_forgot_password"))

            flash(
                f"Incorrect OTP. {5 - new_attempts} attempts remaining.",
                "error"
            )

            return render_template("farmer_reset_password.html")

        # Update password
        password_hash = generate_password_hash(new_password)

        cursor.execute("""
            UPDATE users
            SET password_hash = %s
            WHERE user_id = %s
              AND role = 'farmer'
              AND is_active = 1
        """, (
            password_hash,
            user_id
        ))

        if cursor.rowcount != 1:

            connection.rollback()

            session.pop("farmer_recovery_user_id", None)
            session.pop("farmer_recovery_pending", None)

            flash(
                "Your account could not be verified. Please try again.",
                "error"
            )

            return redirect(url_for("farmer_forgot_password"))

        # Delete used OTP
        cursor.execute("""
            DELETE FROM farmer_password_resets
            WHERE user_id = %s
        """, (user_id,))

        connection.commit()

        # Clear recovery session
        session.pop("farmer_recovery_user_id", None)
        session.pop("farmer_recovery_pending", None)

        flash(
            f"Your username is {reset['username']}. "
            "Your password has been reset successfully.",
            "success"
        )

        return redirect(url_for("farmer_login"))

    except Exception:

        connection.rollback()

        app.logger.exception(
            "Error resetting farmer password."
        )

        flash(
            "Unable to reset your password right now. Please try again.",
            "error"
        )

        return redirect(url_for("farmer_reset_password"))

    finally:
        cursor.close()
        connection.close()


@app.route("/secretary-login", methods=["GET", "POST"])
def secretary_login():
    return role_login("secretary", "secretary_login.html")


@app.route("/operator-forgot-password", methods=["GET", "POST"])
def operator_forgot_password():

    if request.method == "POST":

        username = request.form.get("username", "").strip()

        if not re.fullmatch(r"[A-Za-z0-9_]+", username):
            flash("Please enter a valid username.", "error")
            return render_template("operator_forgot_password.html")

        connection = get_connection()

        if connection is None:
            flash("Database connection failed.", "error")
            return render_template("operator_forgot_password.html")

        cursor = connection.cursor(dictionary=True)

        try:
            # FIND ACTIVE OPERATOR
            cursor.execute("""
                SELECT user_id
                FROM users
                WHERE username = %s
                  AND role = 'operator'
                  AND is_active = 1
                LIMIT 1
            """, (username,))

            user = cursor.fetchone()

            if not user:
                flash(
                    "If the account exists, recovery instructions will be sent.",
                    "success"
                )
                return render_template("operator_forgot_password.html")

            user_id = user["user_id"]

            # GET REGISTERED EMAIL
            cursor.execute("""
                SELECT email
                FROM operators
                WHERE user_id = %s
                LIMIT 1
            """, (user_id,))

            profile = cursor.fetchone()

            if not profile or not profile.get("email"):
                flash(
                    "Registered email is unavailable. Contact your administrator.",
                    "error"
                )
                return render_template("operator_forgot_password.html")

            receiver_email = profile["email"].strip()

            if not receiver_email or "@" not in receiver_email:
                flash("Registered email address is invalid.", "error")
                return render_template("operator_forgot_password.html")

            # CHECK 60-SECOND RESEND COOLDOWN
            cursor.execute("""
                SELECT created_at
                FROM operator_password_otps
                WHERE user_id = %s
                  AND created_at > DATE_SUB(NOW(), INTERVAL 60 SECOND)
                LIMIT 1
            """, (user_id,))

            if cursor.fetchone():
                flash(
                    "Please wait 60 seconds before requesting another OTP.",
                    "error"
                )
                return render_template("operator_forgot_password.html")

            # GENERATE OTP
            otp = f"{secrets.randbelow(1000000):06d}"

            otp_hash = hash_login_email_otp(user_id, otp)

            # SAVE OTP
            cursor.execute("""
                INSERT INTO operator_password_otps
                    (user_id, otp_hash, expires_at, attempts, created_at)
                VALUES (
                    %s,
                    %s,
                    DATE_ADD(NOW(), INTERVAL 5 MINUTE),
                    0,
                    NOW()
                )
                ON DUPLICATE KEY UPDATE
                    otp_hash = %s,
                    expires_at = DATE_ADD(NOW(), INTERVAL 5 MINUTE),
                    attempts = 0,
                    created_at = NOW()
            """, (user_id, otp_hash, otp_hash))

            connection.commit()

        except Exception:
            connection.rollback()
            app.logger.exception("Operator password OTP preparation failed.")
            flash("Unable to process your request.", "error")
            return render_template("operator_forgot_password.html")

        finally:
            cursor.close()
            connection.close()

        # SEND OTP THROUGH BREVO
        try:
            send_login_email_otp(receiver_email, otp)

        except Exception:
            app.logger.exception("Operator password OTP email failed.")

            try:
                cleanup_connection = get_connection()

                if cleanup_connection:
                    cleanup_cursor = cleanup_connection.cursor()

                    cleanup_cursor.execute("""
                        DELETE FROM operator_password_otps
                        WHERE user_id = %s AND otp_hash = %s
                    """, (user_id, otp_hash))

                    cleanup_connection.commit()
                    cleanup_cursor.close()
                    cleanup_connection.close()

            except Exception:
                app.logger.exception("Operator password OTP cleanup failed.")

            flash("Unable to send OTP. Please try again later.", "error")
            return render_template("operator_forgot_password.html")

        # STORE PASSWORD RESET SESSION
        session["operator_reset_user_id"] = user_id

        flash("A password reset OTP has been sent to your registered email.", "success")

        return redirect(url_for("verify_operator_password_otp"))

    return render_template("operator_forgot_password.html")

@app.route("/verify-operator-password-otp", methods=["GET", "POST"])
def verify_operator_password_otp():

    user_id = session.get("operator_reset_user_id")

    if not user_id:
        flash("Please request a password reset OTP first.", "error")
        return redirect(url_for("operator_forgot_password"))

    if request.method == "POST":

        otp = request.form.get("otp", "").strip()

        if not re.fullmatch(r"[0-9]{6}", otp):
            flash("Please enter a valid 6-digit OTP.", "error")
            return render_template("verify_operator_password_otp.html")

        connection = get_connection()

        if connection is None:
            flash("Database connection failed.", "error")
            return render_template("verify_operator_password_otp.html")

        cursor = connection.cursor(dictionary=True)

        try:
            cursor.execute("""
                SELECT otp_hash, expires_at, attempts
                FROM operator_password_otps
                WHERE user_id = %s
                LIMIT 1
            """, (user_id,))

            otp_record = cursor.fetchone()

            if not otp_record:
                session.pop("operator_reset_user_id", None)
                flash("OTP not found. Please request a new OTP.", "error")
                return redirect(url_for("operator_forgot_password"))

            # CHECK ATTEMPT LIMIT
            if otp_record["attempts"] >= 5:
                cursor.execute("""
                    DELETE FROM operator_password_otps
                    WHERE user_id = %s
                """, (user_id,))

                connection.commit()
                session.pop("operator_reset_user_id", None)

                flash("Maximum OTP attempts reached. Request a new OTP.", "error")
                return redirect(url_for("operator_forgot_password"))

            # CHECK EXPIRY
            cursor.execute("""
                SELECT expires_at > NOW() AS is_valid
                FROM operator_password_otps
                WHERE user_id = %s
            """, (user_id,))

            expiry = cursor.fetchone()

            if not expiry or not expiry["is_valid"]:
                cursor.execute("""
                    DELETE FROM operator_password_otps
                    WHERE user_id = %s
                """, (user_id,))

                connection.commit()
                session.pop("operator_reset_user_id", None)

                flash("OTP has expired. Please request a new OTP.", "error")
                return redirect(url_for("operator_forgot_password"))

            # VERIFY OTP
            entered_hash = hash_login_email_otp(user_id, otp)

            if not hmac.compare_digest(
                entered_hash,
                otp_record["otp_hash"]
            ):
                cursor.execute("""
                    UPDATE operator_password_otps
                    SET attempts = attempts + 1
                    WHERE user_id = %s
                """, (user_id,))

                connection.commit()

                flash("Incorrect OTP. Please try again.", "error")
                return render_template("verify_operator_password_otp.html")

            # OTP CORRECT - DELETE USED OTP
            cursor.execute("""
                DELETE FROM operator_password_otps
                WHERE user_id = %s
            """, (user_id,))

            connection.commit()

            session["operator_reset_verified"] = True

            return redirect(url_for("reset_operator_password"))

        except Exception:
            connection.rollback()
            app.logger.exception("Operator OTP verification failed.")

            flash("Unable to verify OTP. Please try again.", "error")
            return render_template("verify_operator_password_otp.html")

        finally:
            cursor.close()
            connection.close()

    return render_template("verify_operator_password_otp.html")

@app.route("/reset-operator-password", methods=["GET", "POST"])
def reset_operator_password():

    user_id = session.get("operator_reset_user_id")

    # CHECK OTP VERIFICATION
    if not user_id or not session.get("operator_reset_verified"):
        flash("Please verify your email OTP first.", "error")
        return redirect(url_for("operator_forgot_password"))

    if request.method == "POST":

        new_password = request.form.get("new_password", "")
        confirm_password = request.form.get("confirm_password", "")

        # CHECK PASSWORD LENGTH
        if len(new_password) < 8:
            flash("Password must contain at least 8 characters.", "error")
            return render_template("reset_operator_password.html")

        # CHECK PASSWORD MATCH
        if new_password != confirm_password:
            flash("Passwords do not match.", "error")
            return render_template("reset_operator_password.html")

        connection = get_connection()

        if connection is None:
            flash("Database connection failed.", "error")
            return render_template("reset_operator_password.html")

        cursor = connection.cursor(dictionary=True)

        try:
            # CONFIRM THAT THIS IS AN ACTIVE OPERATOR
            cursor.execute("""
                SELECT user_id
                FROM users
                WHERE user_id = %s
                  AND role = 'operator'
                  AND is_active = 1
                LIMIT 1
            """, (user_id,))

            user = cursor.fetchone()

            if not user:
                session.pop("operator_reset_user_id", None)
                session.pop("operator_reset_verified", None)

                flash("Operator account not found.", "error")
                return redirect(url_for("operator_login"))

            # HASH NEW PASSWORD
            new_password_hash = generate_password_hash(new_password)

            # UPDATE PASSWORD
            cursor.execute("""
                UPDATE users
                SET password_hash = %s
                WHERE user_id = %s
                  AND role = 'operator'
            """, (new_password_hash, user_id))

            connection.commit()

            # CLEAR PASSWORD RESET SESSION
            session.pop("operator_reset_user_id", None)
            session.pop("operator_reset_verified", None)

            flash(
                "Your password has been changed successfully. Please log in.",
                "success"
            )

            return redirect(url_for("operator_login"))

        except Exception:
            connection.rollback()
            app.logger.exception("Operator password reset failed.")

            flash("Unable to update password. Please try again.", "error")
            return render_template("reset_operator_password.html")

        finally:
            cursor.close()
            connection.close()

    return render_template("reset_operator_password.html")

# --------------------------------------------------
# OPERATOR DASHBOARD
# --------------------------------------------------

@app.route("/operator")
@login_required
def operator_dashboard():

    if current_user.role not in ["operator", "secretary"]:
        return "Access denied", 403

    if current_user.role == "secretary":
        return render_template("operator_dashboard.html")

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.", "error")
        return redirect(url_for("home"))

    cursor = connection.cursor(dictionary=True)

    try:
        selected_collection_date = request.args.get(
            "collection_date", ""
        ).strip() or date.today().isoformat()
        selected_collection_shift = request.args.get(
            "collection_shift", ""
        ).strip().capitalize()

        if selected_collection_shift not in ("", "Morning", "Evening"):
            flash("Select a valid milk collection shift.", "error")
            return redirect(url_for("operator_dashboard"))

        parsed_collection_date = None
        if selected_collection_date:
            try:
                parsed_collection_date = date.fromisoformat(
                    selected_collection_date
                )
            except ValueError:
                flash("Select a valid collection date.", "error")
                return redirect(url_for("operator_dashboard"))

        show_all_recent_deliveries = request.args.get("show_all") == "1"
        show_recent_deliveries_more = False

        cursor.execute("""
            SELECT
                o.operator_name,
                o.email,
                o.phone,
                d.dairy_id,
                d.dairy_name,
                d.dairy_code
            FROM operators o
            JOIN dairies d
                ON o.dairy_id = d.dairy_id
            WHERE o.user_id = %s
        """, (current_user.id,))

        operator = cursor.fetchone()

        if operator:
            dairy_id = operator["dairy_id"]

            cursor.execute("""
                SELECT
                    CURDATE() AS report_date,
                    COUNT(DISTINCT f.farmer_id) AS total_farmers,
                    COUNT(DISTINCT CASE
                        WHEN u.is_active = 1 THEN f.farmer_id
                    END) AS active_farmers,
                    COALESCE(SUM(CASE
                        WHEN d.delivery_date = CURDATE()
                         AND d.status = 'Accepted'
                        THEN d.litres ELSE 0
                    END), 0) AS today_total_litres,
                    COALESCE(SUM(CASE
                        WHEN d.delivery_date = CURDATE()
                         AND d.status = 'Accepted'
                         AND d.shift = 'morning'
                        THEN d.litres ELSE 0
                    END), 0) AS morning_litres,
                    COALESCE(SUM(CASE
                        WHEN d.delivery_date = CURDATE()
                         AND d.status = 'Accepted'
                         AND d.shift = 'evening'
                        THEN d.litres ELSE 0
                    END), 0) AS evening_litres,
                    COALESCE(SUM(CASE
                        WHEN d.delivery_date = CURDATE()
                         AND d.status = 'Accepted'
                        THEN d.amount ELSE 0
                    END), 0) AS today_total_amount
                FROM farmers f
                LEFT JOIN users u
                    ON f.user_id = u.user_id
                LEFT JOIN deliveries d
                    ON f.farmer_id = d.farmer_id
                WHERE f.dairy_id = %s
            """, (dairy_id,))
            collection_stats = cursor.fetchone()

            cursor.execute("""
                SELECT
                    d.delivery_date,
                    COALESCE(SUM(CASE
                        WHEN d.shift = 'morning' THEN d.litres ELSE 0
                    END), 0) AS morning_litres,
                    COALESCE(SUM(CASE
                        WHEN d.shift = 'evening' THEN d.litres ELSE 0
                    END), 0) AS evening_litres
                FROM deliveries d
                JOIN farmers f
                    ON d.farmer_id = f.farmer_id
                WHERE f.dairy_id = %s
                  AND d.status = 'Accepted'
                  AND d.delivery_date >= DATE_SUB(CURDATE(), INTERVAL 29 DAY)
                  AND d.delivery_date <= CURDATE()
                GROUP BY d.delivery_date
                ORDER BY d.delivery_date
            """, (dairy_id,))
            trend_rows = cursor.fetchall()
            collection_trend, trend_max_litres = build_daily_collection_trend(
                trend_rows,
                collection_stats["report_date"],
                days=30
            )

            if selected_collection_shift:
                recent_conditions = [
                    "f.dairy_id = %s",
                    "d.delivery_date = %s",
                    "LOWER(d.shift) = %s"
                ]
                recent_params = [
                    dairy_id,
                    parsed_collection_date,
                    selected_collection_shift.lower()
                ]
                recent_query = """
                    SELECT
                        d.delivery_date,
                        f.name AS farmer_name,
                        d.shift,
                        d.litres,
                        d.fat,
                        d.amount,
                        d.status
                    FROM deliveries d
                    JOIN farmers f
                        ON d.farmer_id = f.farmer_id
                    WHERE """ + " AND ".join(recent_conditions) + """
                    ORDER BY d.delivery_date DESC, d.delivery_id DESC
                """
                if not show_all_recent_deliveries:
                    recent_query += " LIMIT 11"

                cursor.execute(recent_query, tuple(recent_params))
                recent_deliveries = cursor.fetchall()
                if not show_all_recent_deliveries:
                    show_recent_deliveries_more = len(recent_deliveries) > 10
                    recent_deliveries = recent_deliveries[:10]
            else:
                recent_deliveries = []

            cursor.execute("""
                SELECT name, village, created_at
                FROM farmers
                WHERE dairy_id = %s
                ORDER BY created_at DESC, farmer_id DESC
                LIMIT 5
            """, (dairy_id,))
            recent_farmers = cursor.fetchall()

    finally:
        cursor.close()
        connection.close()

    if operator is None:
        flash("Operator profile or dairy details not found.", "error")
        return redirect(url_for("home"))

    return render_template(
        "operator_dashboard.html",
        operator=operator,
        collection_stats=collection_stats,
        collection_trend=collection_trend,
        trend_max_litres=trend_max_litres,
        recent_deliveries=recent_deliveries,
        recent_farmers=recent_farmers,
        collection_date=selected_collection_date,
        collection_shift=selected_collection_shift,
        show_all_recent_deliveries=show_all_recent_deliveries,
        show_recent_deliveries_more=show_recent_deliveries_more
    )
# --------------------------------------------------
# OPERATOR PROFILE
# --------------------------------------------------

OPERATOR_PROFILE_COUNTRY_CODES = (
    ("+91", "India (+91)"),
    ("+1", "USA / Canada (+1)"),
    ("+44", "United Kingdom (+44)"),
    ("+61", "Australia (+61)"),
    ("+971", "UAE (+971)"),
    ("+966", "Saudi Arabia (+966)"),
    ("+65", "Singapore (+65)"),
    ("+60", "Malaysia (+60)"),
    ("+49", "Germany (+49)"),
    ("+33", "France (+33)"),
    ("+81", "Japan (+81)"),
    ("+86", "China (+86)"),
    ("+27", "South Africa (+27)"),
    ("+94", "Sri Lanka (+94)"),
    ("+880", "Bangladesh (+880)"),
    ("+977", "Nepal (+977)"),
    ("+92", "Pakistan (+92)")
)


def _split_operator_phone(phone):
    phone = phone or ""
    country_code = next(
        (
            code
            for code, _ in sorted(
                OPERATOR_PROFILE_COUNTRY_CODES,
                key=lambda item: len(item[0]),
                reverse=True
            )
            if phone.startswith(code)
        ),
        ""
    )
    return country_code, phone[len(country_code):]


def _get_operator_profile(cursor, user_id):
    cursor.execute("""
        SELECT
            u.username,
            o.operator_name,
            o.email,
            o.phone,
            d.dairy_id,
            d.dairy_name,
            d.address
        FROM operators o
        JOIN users u
            ON o.user_id = u.user_id
        JOIN dairies d
            ON o.dairy_id = d.dairy_id
        WHERE o.user_id = %s
    """, (user_id,))
    return cursor.fetchone()


@app.route("/operator-profile")
@login_required
def operator_profile():

    if current_user.role != "operator":
        return "Access denied", 403

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.", "error")
        return redirect(url_for("operator_dashboard"))

    cursor = connection.cursor(dictionary=True)

    try:
        operator = _get_operator_profile(cursor, current_user.id)

    finally:
        cursor.close()
        connection.close()

    if operator is None:
        flash("Operator profile not found.", "error")
        return redirect(url_for("operator_dashboard"))

    phone_country_code, phone_mobile = _split_operator_phone(
        operator.get("phone")
    )
    operator["phone_display"] = " ".join(
        part for part in (phone_country_code, phone_mobile) if part
    )

    return render_template(
        "operator_profile.html",
        operator=operator,
        edit_mode=False,
        errors={}
    )


# --------------------------------------------------
# EDIT OPERATOR PROFILE
# --------------------------------------------------

@app.route("/edit-operator-profile", methods=["GET", "POST"])
@login_required
def edit_operator_profile():

    if current_user.role != "operator":
        return "Access denied", 403

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.", "error")
        return redirect(url_for("operator_profile"))

    cursor = connection.cursor(dictionary=True)

    try:
        if request.method == "GET":
            operator = _get_operator_profile(cursor, current_user.id)
            if operator is None:
                flash("Operator profile not found.", "error")
                return redirect(url_for("operator_dashboard"))

            selected_country_code, mobile = _split_operator_phone(
                operator.get("phone")
            )
            return render_template(
                "operator_profile.html",
                operator=operator,
                edit_mode=True,
                errors={},
                country_codes=OPERATOR_PROFILE_COUNTRY_CODES,
                selected_country_code=selected_country_code,
                mobile=mobile
            )

        connection.start_transaction()
        operator = _get_operator_profile(cursor, current_user.id)

        if operator is None:
            connection.rollback()
            flash("Operator profile not found.", "error")
            return redirect(url_for("operator_dashboard"))

        selected_country_code, mobile = _split_operator_phone(
            operator.get("phone")
        )
        form_values = {
            "operator_name": request.form.get("operator_name", "").strip(),
            "username": request.form.get("username", "").strip(),
            "country_code": request.form.get("country_code", "").strip(),
            "mobile": request.form.get("mobile", "").strip(),
            "email": request.form.get("email", "").strip(),
            "dairy_name": request.form.get("dairy_name", "").strip(),
            "address": request.form.get("address", "").strip(),
        }
        selected_country_code = form_values["country_code"]
        mobile = form_values["mobile"]
        errors = {}

        if not form_values["operator_name"]:
            errors["operator_name"] = "Operator name is required."
        elif not PERSON_NAME_PATTERN.fullmatch(form_values["operator_name"]):
            errors["operator_name"] = (
                "Operator name must contain English letters and spaces only."
            )
        elif len(form_values["operator_name"]) > 100:
            errors["operator_name"] = "Operator name must not exceed 100 characters."

        username = form_values["username"]
        if not username or len(username) > 50:
            errors["username"] = "Username is required and must not exceed 50 characters."
        elif not USERNAME_PATTERN.fullmatch(username):
            errors["username"] = USERNAME_VALIDATION_MESSAGE

        valid_country_codes = {
            code for code, _ in OPERATOR_PROFILE_COUNTRY_CODES
        }
        if form_values["country_code"] not in valid_country_codes:
            errors["phone"] = "Select a valid country code."
        if not re.fullmatch(r"[0-9]{10}", mobile):
            errors["phone"] = "Enter exactly 10 digits after the selected country code."

        email_pattern = (
            r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+"
            r"@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
            r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
        )
        email = form_values["email"]
        if email and (
            len(email) > 150 or not re.fullmatch(email_pattern, email)
        ):
            errors["email"] = "Please enter a valid email address (maximum 150 characters)."

        dairy_name = form_values["dairy_name"]
        if not dairy_name or len(dairy_name) > 150:
            errors["dairy_name"] = "Dairy name is required and must not exceed 150 characters."
        elif not PERSON_NAME_PATTERN.fullmatch(dairy_name):
            errors["dairy_name"] = DAIRY_NAME_VALIDATION_MESSAGE

        address = form_values["address"]
        if not address or len(address) > 255:
            errors["address"] = "Dairy address is required and must not exceed 255 characters."

        if username and username != operator["username"]:
            cursor.execute("""
                SELECT user_id
                FROM users
                WHERE BINARY username = BINARY %s
                  AND user_id <> %s
                LIMIT 1
            """, (username, current_user.id))
            if cursor.fetchone():
                errors["username"] = USERNAME_DUPLICATE_MESSAGE

        if "dairy_name" not in errors:
            cursor.execute("""
                SELECT dairy_id
                FROM dairies
                WHERE LOWER(TRIM(dairy_name)) = LOWER(%s)
                  AND dairy_id <> %s
                LIMIT 1
            """, (dairy_name, operator["dairy_id"]))
            if cursor.fetchone():
                errors["dairy_name"] = DAIRY_NAME_DUPLICATE_MESSAGE

        if errors:
            connection.rollback()
            displayed_operator = dict(operator)
            displayed_operator.update(form_values)
            flash("Please correct the highlighted fields.", "error")
            return render_template(
                "operator_profile.html",
                operator=displayed_operator,
                edit_mode=True,
                errors=errors,
                country_codes=OPERATOR_PROFILE_COUNTRY_CODES,
                selected_country_code=selected_country_code,
                mobile=mobile
            ), 400

        if username != operator["username"]:
            cursor.execute("""
                UPDATE users
                SET username = %s
                WHERE user_id = %s
            """, (username, current_user.id))

        cursor.execute("""
            UPDATE operators
            SET
                operator_name = %s,
                email = %s,
                phone = %s
            WHERE user_id = %s
        """, (
            form_values["operator_name"],
            email or None,
            form_values["country_code"] + mobile,
            current_user.id
        ))

        cursor.execute("""
            UPDATE dairies
            SET dairy_name = %s, address = %s
            WHERE dairy_id = %s
        """, (
            dairy_name,
            address,
            operator["dairy_id"]
        ))

        connection.commit()
        flash("Operator profile updated successfully!", "success")
        return redirect(url_for("operator_profile"))

    except Exception as error:
        connection.rollback()
        app.logger.exception("Operator profile update failed: %s", error)
        if (
            getattr(error, "errno", None) == 1062
            and "unique_dairy_name" in str(error)
        ):
            flash(DAIRY_NAME_DUPLICATE_MESSAGE, "error")
        else:
            flash("Unable to update operator profile. Please try again.", "error")
        return redirect(url_for("operator_profile"))

    finally:
        cursor.close()
        connection.close()
# --------------------------------------------------
# FARMER DASHBOARD
# --------------------------------------------------

@app.route("/farmer")
@login_required
def farmer_dashboard():

    if current_user.role != "farmer":
        return "Access denied", 403

    farmer_id = get_logged_in_farmer_id()

    if farmer_id is None:
        flash("Farmer profile not found.", "error")
        return redirect(url_for("home"))

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.", "error")
        return redirect(url_for("home"))

    cursor = connection.cursor(dictionary=True)

    try:

        # Get unread notifications.
        cursor.execute("""
            SELECT
                notification_id,
                message,
                created_at
            FROM farmer_notifications
            WHERE farmer_id = %s
              AND is_read = 0
            ORDER BY created_at DESC
        """, (farmer_id,))

        notifications = cursor.fetchall()

        cursor.execute(
            "SELECT dairy_id FROM farmers WHERE farmer_id = %s",
            (farmer_id,)
        )
        farmer_row = cursor.fetchone()
        current_period = get_active_payment_period(
            cursor, farmer_row["dairy_id"]
        )

        cursor.execute("""
            SELECT
                CURDATE() AS report_date,
                COALESCE(SUM(CASE
                    WHEN delivery_date = CURDATE()
                     AND status = 'Accepted'
                    THEN litres ELSE 0
                END), 0) AS today_litres,
                COALESCE(SUM(CASE
                    WHEN delivery_date = CURDATE()
                     AND status = 'Accepted'
                     AND shift = 'morning'
                    THEN litres ELSE 0
                END), 0) AS morning_litres,
                COALESCE(SUM(CASE
                    WHEN delivery_date = CURDATE()
                     AND status = 'Accepted'
                     AND shift = 'evening'
                    THEN litres ELSE 0
                END), 0) AS evening_litres,
                COALESCE(SUM(CASE
                    WHEN status = 'Accepted'
                     AND delivery_date BETWEEN %s AND %s
                    THEN litres ELSE 0
                END), 0) AS total_litres,
                COALESCE(SUM(CASE
                    WHEN status = 'Accepted'
                     AND delivery_date BETWEEN %s AND %s
                    THEN amount ELSE 0
                END), 0) AS total_amount
            FROM deliveries
            WHERE farmer_id = %s
        """, (
            current_period[0],
            current_period[1],
            current_period[0],
            current_period[1],
            farmer_id
        ))
        milk_stats = cursor.fetchone()

        cursor.execute("""
            SELECT COALESCE(SUM(amount), 0) AS total_advances
            FROM advances
            WHERE farmer_id = %s
              AND advance_date BETWEEN %s AND %s
        """, (farmer_id, current_period[0], current_period[1]))
        advance_stats = cursor.fetchone()

        previous_period_start, previous_period_end = latest_completed_period(
            date.today()
        )
        cursor.execute("""
            SELECT COALESCE(SUM(amount), 0) AS total_amount
            FROM deliveries
            WHERE farmer_id = %s
              AND status = 'Accepted'
              AND delivery_date BETWEEN %s AND %s
        """, (farmer_id, previous_period_start, previous_period_end))
        previous_period_stats = cursor.fetchone()

        cursor.execute("""
            SELECT
                period_start,
                period_end,
                total_litres,
                total_amount,
                advance_total,
                net_payable,
                status
            FROM payment_statements
            WHERE farmer_id = %s
              AND period_start = %s
              AND period_end = %s
            ORDER BY period_start DESC, statement_id DESC
            LIMIT 1
        """, (farmer_id, current_period[0], current_period[1]))
        current_statement = cursor.fetchone()

        cursor.execute("""
            SELECT
                delivery_date,
                COALESCE(SUM(CASE
                    WHEN shift = 'morning' THEN litres ELSE 0
                END), 0) AS morning_litres,
                COALESCE(SUM(CASE
                    WHEN shift = 'evening' THEN litres ELSE 0
                END), 0) AS evening_litres
            FROM deliveries
            WHERE farmer_id = %s
              AND status = 'Accepted'
              AND delivery_date >= DATE_SUB(CURDATE(), INTERVAL 29 DAY)
              AND delivery_date <= CURDATE()
            GROUP BY delivery_date
            ORDER BY delivery_date
        """, (farmer_id,))
        trend_rows = cursor.fetchall()
        collection_trend, trend_max_litres = build_daily_collection_trend(
            trend_rows,
            milk_stats["report_date"],
            days=30
        )

        cursor.execute("""
            SELECT
                delivery_date,
                shift,
                litres,
                fat,
                amount,
                status
            FROM deliveries
            WHERE farmer_id = %s
            ORDER BY delivery_date DESC, delivery_id DESC
            LIMIT 8
        """, (farmer_id,))
        recent_deliveries = cursor.fetchall()

        cursor.execute("""
            SELECT
                ps.period_start,
                ps.period_end,
                ps.net_payable,
                p.amount_paid,
                p.payment_date
            FROM payment_statements ps
            LEFT JOIN payments p
                ON ps.statement_id = p.statement_id
            WHERE ps.farmer_id = %s
              AND ps.status IN ('Finalized', 'Paid')
            ORDER BY ps.period_end DESC, ps.statement_id DESC
            LIMIT 5
        """, (farmer_id,))
        recent_payments = cursor.fetchall()
        for statement in recent_payments:
            statement["is_canonical_period"] = (
                get_payment_period(statement["period_start"])
                == (
                    statement["period_start"],
                    statement["period_end"]
                )
            )

        # Mark displayed notifications as read.
        if notifications:

            notification_ids = [
                item["notification_id"]
                for item in notifications
            ]

            placeholders = ",".join(
                ["%s"] * len(notification_ids)
            )

            cursor.execute(f"""
                UPDATE farmer_notifications
                SET is_read = 1
                WHERE notification_id IN ({placeholders})
            """, tuple(notification_ids))

            connection.commit()

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "farmer_dashboard.html",
        notifications=notifications,
        milk_stats=milk_stats,
        advance_stats=advance_stats,
        previous_period_stats=previous_period_stats,
        previous_period_start=previous_period_start,
        previous_period_end=previous_period_end,
        current_period_start=current_period[0],
        current_period_end=current_period[1],
        current_statement=current_statement,
        collection_trend=collection_trend,
        trend_max_litres=trend_max_litres,
        recent_deliveries=recent_deliveries,
        recent_payments=recent_payments
    )


def _get_farmer_profile(cursor, farmer_id, user_id):
    cursor.execute("""
        SELECT
            f.farmer_id,
            f.dairy_farmer_no,
            f.name,
            f.address,
            f.phone,
            f.email,
            u.username,
            d.dairy_name
        FROM farmers f
        JOIN users u
            ON f.user_id = u.user_id
        LEFT JOIN dairies d
            ON f.dairy_id = d.dairy_id
        WHERE f.farmer_id = %s
          AND f.user_id = %s
    """, (farmer_id, user_id))
    return cursor.fetchone()


@app.route("/farmer-profile")
@login_required
def farmer_profile():

    if current_user.role != "farmer":
        return "Access denied", 403

    farmer_id = get_logged_in_farmer_id()

    if farmer_id is None:
        flash("Farmer profile not found.", "error")
        return redirect(url_for("home"))

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.", "error")
        return redirect(url_for("farmer_dashboard"))

    cursor = connection.cursor(dictionary=True)

    try:
        farmer = _get_farmer_profile(cursor, farmer_id, current_user.id)

        if farmer is None:
            flash("Farmer profile not found.", "error")
            return redirect(url_for("farmer_dashboard"))

        phone = farmer.get("phone") or ""
        farmer["phone_display"] = phone or "Not provided"
        for country_code in ("+91", "+1", "+44", "+61", "+971"):
            if phone.startswith(country_code):
                farmer["phone_display"] = (
                    f"{country_code} {phone[len(country_code):]}"
                )
                break

        return render_template("farmer_profile.html", farmer=farmer)

    except Exception as error:
        connection.rollback()
        app.logger.exception("Farmer Profile Error: %s", error)
        flash("Unable to process your profile. Please try again.", "error")
        return redirect(url_for("farmer_dashboard"))

    finally:
        cursor.close()
        connection.close()


@app.route("/edit-farmer-profile", methods=["GET", "POST"])
@login_required
def edit_farmer_profile():

    if current_user.role != "farmer":
        return "Access denied", 403

    farmer_id = get_logged_in_farmer_id()

    if farmer_id is None:
        flash("Farmer profile not found.", "error")
        return redirect(url_for("home"))

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.", "error")
        return redirect(url_for("farmer_profile"))

    cursor = connection.cursor(dictionary=True)

    try:
        country_lengths = {
            "+91": 10,
            "+1": 10,
            "+44": 10,
            "+61": 9,
            "+971": 9
        }
        country_codes = list(country_lengths)
        errors = {}
        farmer = _get_farmer_profile(cursor, farmer_id, current_user.id)

        if farmer is None:
            flash("Farmer profile not found.", "error")
            return redirect(url_for("farmer_dashboard"))

        phone = farmer.get("phone") or ""
        original_country_code = "+91"
        original_mobile = phone

        for code in country_codes:
            if phone.startswith(code):
                original_country_code = code
                original_mobile = phone[len(code):]
                break

        original_values = {
            "name": farmer.get("name") or "",
            "username": farmer.get("username") or "",
            "country_code": original_country_code,
            "mobile": original_mobile,
            "email": farmer.get("email") or "",
            "address": farmer.get("address") or ""
        }
        form_values = dict(original_values)

        if request.method == "POST":
            form_values = {
                "name": request.form.get("name", "").strip(),
                "username": request.form.get("username", "").strip(),
                "country_code": request.form.get("country_code", "").strip(),
                "mobile": request.form.get("mobile", "").strip(),
                "email": request.form.get("email", "").strip(),
                "address": request.form.get("address", "").strip()
            }
            name = form_values["name"]
            username = form_values["username"]
            country_code = form_values["country_code"]
            mobile = form_values["mobile"]
            email = form_values["email"]
            address = form_values["address"]

            if not name:
                errors["name"] = "Farmer name is required."
            elif (
                len(name) > 100
                or not PERSON_NAME_PATTERN.fullmatch(name)
                or not any(character.isalpha() for character in name)
            ):
                errors["name"] = FARMER_NAME_VALIDATION_MESSAGE

            if not username or len(username) > 50:
                errors["username"] = (
                    "Username is required and must not exceed 50 characters."
                )
            elif not USERNAME_PATTERN.fullmatch(username):
                errors["username"] = USERNAME_VALIDATION_MESSAGE

            expected_length = country_lengths.get(country_code)
            if expected_length is None:
                errors["phone"] = "Select a valid country code."
            elif not re.fullmatch(rf"[0-9]{{{expected_length}}}", mobile):
                errors["phone"] = (
                    f"Enter exactly {expected_length} digits for this country code."
                )

            email_pattern = (
                r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+"
                r"@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$"
            )
            if not email:
                errors["email"] = "Email address is required."
            elif not re.fullmatch(email_pattern, email):
                errors["email"] = "Please enter a valid email address."

            if not address:
                errors["address"] = "Address is required."
            elif (
                len(address) > 255
                or not FARMER_ADDRESS_PATTERN.fullmatch(address)
            ):
                errors["address"] = (
                    "Use letters, numbers, spaces and common address punctuation "
                    "(maximum 255 characters)."
                )

            if (
                username
                and username != current_user.username
                and USERNAME_PATTERN.fullmatch(username)
            ):
                cursor.execute("""
                    SELECT user_id
                    FROM users
                    WHERE BINARY username = BINARY %s
                      AND user_id <> %s
                    LIMIT 1
                """, (username, current_user.id))
                if cursor.fetchone():
                    errors["username"] = USERNAME_DUPLICATE_MESSAGE

            if errors:
                flash("Please correct the highlighted fields.", "error")
            else:
                if username != current_user.username:
                    cursor.execute("""
                        UPDATE users
                        SET username = %s
                        WHERE user_id = %s
                          AND role = 'farmer'
                    """, (username, current_user.id))

                cursor.execute("""
                    UPDATE farmers
                    SET name = %s,
                        address = %s,
                        phone = %s,
                        email = %s
                    WHERE farmer_id = %s
                      AND user_id = %s
                """, (
                    name,
                    address,
                    country_code + mobile,
                    email,
                    farmer_id,
                    current_user.id
                ))

                connection.commit()
                flash("Your profile has been updated successfully.", "success")
                return redirect(url_for("farmer_profile"))

        return render_template(
            "edit_farmer_profile.html",
            farmer=farmer,
            country_codes=country_codes,
            form_values=form_values,
            original_values=original_values,
            errors=errors,
            edit_mode=True
        )

    except Exception as error:
        connection.rollback()
        app.logger.exception("Farmer Profile Update Error: %s", error)
        flash("Unable to process your profile. Please try again.", "error")
        return redirect(url_for("farmer_profile"))

    finally:
        cursor.close()
        connection.close()

# --------------------------------------------------
# FARMER MILK RECORDS
# --------------------------------------------------

@app.route("/my-milk-records")
@login_required
def farmer_milk_records():

    if current_user.role != "farmer":
        return "Access denied", 403

    farmer_id = get_logged_in_farmer_id()

    if farmer_id is None:
        flash("Farmer profile not found.")
        return redirect(url_for("farmer_dashboard"))

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("farmer_dashboard"))

    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT dairy_id
            FROM farmers
            WHERE farmer_id = %s
        """, (farmer_id,))
        farmer = cursor.fetchone()
        if not farmer:
            flash("Farmer profile not found.")
            return redirect(url_for("farmer_dashboard"))

        period_start, period_end = get_active_payment_period(
            cursor, farmer["dairy_id"]
        )

        cursor.execute("""
            SELECT
                delivery_id,
                delivery_date,
                shift,
                litres,
                fat,
                rate_per_litre,
                amount,
                status
            FROM deliveries
            WHERE farmer_id = %s
              AND delivery_date BETWEEN %s AND %s
            ORDER BY delivery_date DESC, delivery_id DESC
        """, (farmer_id, period_start, period_end))

        deliveries = cursor.fetchall()

        cursor.execute("""
            SELECT
                COALESCE(SUM(CASE
                    WHEN status = 'Accepted' AND LOWER(shift) = 'morning'
                    THEN litres ELSE 0 END), 0) AS morning_litres,
                COALESCE(SUM(CASE
                    WHEN status = 'Accepted' AND LOWER(shift) = 'evening'
                    THEN litres ELSE 0 END), 0) AS evening_litres,
                COALESCE(SUM(CASE WHEN status = 'Accepted' THEN litres ELSE 0 END), 0)
                    AS period_total_litres,
                COALESCE(SUM(CASE WHEN status = 'Accepted' THEN amount ELSE 0 END), 0)
                    AS period_total_amount
            FROM deliveries
            WHERE farmer_id = %s
              AND delivery_date BETWEEN %s AND %s
        """, (farmer_id, period_start, period_end))
        period_totals = cursor.fetchone()

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "farmer_milk_records.html",
        deliveries=deliveries,
        period_start=period_start,
        period_end=period_end,
        morning_litres=period_totals["morning_litres"],
        evening_litres=period_totals["evening_litres"],
        period_total_litres=period_totals["period_total_litres"],
        period_total_amount=period_totals["period_total_amount"]
    )
# --------------------------------------------------
# FARMER 10-DAY PAYMENT STATEMENTS
# --------------------------------------------------

@app.route("/my-payment-statements")
@login_required
def farmer_payment_statements():

    if current_user.role != "farmer":
        return "Access denied", 403

    farmer_id = get_logged_in_farmer_id()

    if farmer_id is None:
        flash("Farmer profile not found.")
        return redirect(url_for("farmer_dashboard"))

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("farmer_dashboard"))

    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT
                statement_id,
                period_start,
                period_end,
                total_litres,
                total_amount,
                advance_total,
                net_payable,
                status
            FROM payment_statements
            WHERE farmer_id = %s
            ORDER BY period_start DESC
        """, (farmer_id,))

        statements = cursor.fetchall()

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "farmer_payment_statements.html",
        statements=statements
    )
# --------------------------------------------------
# SECRETARY DASHBOARD
# --------------------------------------------------


@app.route("/secretary")
@login_required
def secretary_dashboard():

    if current_user.role != "secretary":
        return "Access denied", 403

    selected_collection_date = request.args.get(
        "collection_date",
        date.today().isoformat()
    ).strip()
    try:
        selected_collection_date = date.fromisoformat(
            selected_collection_date
        )
    except ValueError:
        flash("Please select a valid collection date.", "error")
        return redirect(url_for("secretary_dashboard"))

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("home"))

    cursor = connection.cursor(dictionary=True)

    dashboard_stats = {
        "total_dairies": 0,
        "active_dairies": 0,
        "total_farmers": 0,
        "today_total_litres": 0,
        "today_total_amount": 0
    }
    dairy_performance = []
    performance_max_litres = 0
    collection_trend = []
    trend_max_litres = 0
    dairy_collection_summaries = []

    try:
        cursor.execute("""
            SELECT
                d.dairy_id,
                d.dairy_code,
                d.dairy_name,
                d.address,
                d.created_at,
                o.operator_name,
                o.phone,
                COUNT(f.farmer_id) AS total_farmers

            FROM dairies d

            LEFT JOIN operators o
                ON d.dairy_id = o.dairy_id

            LEFT JOIN farmers f
                ON d.dairy_id = f.dairy_id

            WHERE d.created_by_user_id = %s

            GROUP BY
                d.dairy_id,
                d.dairy_code,
                d.dairy_name,
                d.address,
                d.created_at,
                o.operator_name,
                o.phone

            ORDER BY d.created_at DESC, d.dairy_id DESC
        """, (current_user.id,))

        dairies = cursor.fetchall()

        cursor.execute("""
            SELECT
                COUNT(DISTINCT da.dairy_id) AS total_dairies,
                COUNT(DISTINCT CASE
                    WHEN ou.is_active = 1 THEN da.dairy_id
                END) AS active_dairies,
                COUNT(DISTINCT f.farmer_id) AS total_farmers,
                COALESCE(SUM(CASE
                    WHEN d.delivery_date = CURDATE()
                     AND d.status = 'Accepted'
                    THEN d.litres ELSE 0
                END), 0) AS today_total_litres,
                COALESCE(SUM(CASE
                    WHEN d.delivery_date = CURDATE()
                     AND d.status = 'Accepted'
                    THEN d.amount ELSE 0
                END), 0) AS today_total_amount
            FROM dairies da
            LEFT JOIN operators o
                ON da.dairy_id = o.dairy_id
            LEFT JOIN users ou
                ON o.user_id = ou.user_id
            LEFT JOIN farmers f
                ON da.dairy_id = f.dairy_id
            LEFT JOIN deliveries d
                ON f.farmer_id = d.farmer_id
            WHERE da.created_by_user_id = %s
        """, (current_user.id,))
        dashboard_stats = cursor.fetchone()

        cursor.execute("""
            SELECT
                da.dairy_id,
                da.dairy_name,
                COUNT(DISTINCT f.farmer_id) AS total_farmers,
                COALESCE(SUM(CASE
                    WHEN d.status = 'Accepted' THEN d.litres ELSE 0
                END), 0) AS today_litres,
                COALESCE(SUM(CASE
                    WHEN d.status = 'Accepted' THEN d.amount ELSE 0
                END), 0) AS today_amount
            FROM dairies da
            LEFT JOIN farmers f
                ON da.dairy_id = f.dairy_id
            LEFT JOIN deliveries d
                ON f.farmer_id = d.farmer_id
               AND d.delivery_date = CURDATE()
            WHERE da.created_by_user_id = %s
            GROUP BY da.dairy_id, da.dairy_name
            ORDER BY today_litres DESC, da.dairy_name
        """, (current_user.id,))
        dairy_performance = cursor.fetchall()
        for dairy in dairy_performance:
            dairy["today_litres"] = float(dairy["today_litres"] or 0)
        performance_max_litres = max(
            [item["today_litres"] for item in dairy_performance] or [0]
        )

        cursor.execute("""
            SELECT
                DATE_FORMAT(d.delivery_date, '%Y-%m') AS collection_month,
                COALESCE(SUM(d.litres), 0) AS total_litres
            FROM deliveries d
            JOIN farmers f
                ON d.farmer_id = f.farmer_id
            JOIN dairies da
                ON f.dairy_id = da.dairy_id
            WHERE d.status = 'Accepted'
              AND da.created_by_user_id = %s
              AND d.delivery_date >= DATE_FORMAT(
                  DATE_SUB(CURDATE(), INTERVAL 5 MONTH),
                  '%Y-%m-01'
              )
              AND d.delivery_date <= CURDATE()
            GROUP BY DATE_FORMAT(d.delivery_date, '%Y-%m')
            ORDER BY collection_month
        """, (current_user.id,))
        trend_rows = cursor.fetchall()
        litres_by_month = {
            row["collection_month"]: float(row["total_litres"] or 0)
            for row in trend_rows
        }
        today = date.today()
        current_month_index = today.year * 12 + today.month - 1
        collection_trend = []
        for offset in range(5, -1, -1):
            month_index = current_month_index - offset
            month_year, month_number = divmod(month_index, 12)
            month_number += 1
            month_key = "%04d-%02d" % (month_year, month_number)
            collection_trend.append({
                "label": date(month_year, month_number, 1).strftime("%b %Y"),
                "total_litres": litres_by_month.get(month_key, 0)
            })
        trend_max_litres = max(
            [item["total_litres"] for item in collection_trend] or [0]
        )

        cursor.execute("""
            SELECT
                da.dairy_id,
                da.dairy_name,
                COUNT(CASE
                    WHEN d.status = 'Accepted' THEN d.delivery_id
                END) AS accepted_deliveries,
                COALESCE(SUM(CASE
                    WHEN d.status = 'Accepted' THEN d.litres ELSE 0
                END), 0) AS total_litres,
                COALESCE(SUM(CASE
                    WHEN d.status = 'Accepted' THEN d.amount ELSE 0
                END), 0) AS total_amount
            FROM dairies da
            LEFT JOIN farmers f
                ON da.dairy_id = f.dairy_id
            LEFT JOIN deliveries d
                ON f.farmer_id = d.farmer_id
               AND d.delivery_date = %s
            WHERE da.created_by_user_id = %s
            GROUP BY da.dairy_id, da.dairy_name
            ORDER BY total_litres DESC, da.dairy_name
        """, (selected_collection_date, current_user.id))
        dairy_collection_summaries = cursor.fetchall()

    except Exception as error:
        print("Secretary Dashboard Error:", error)
        flash("Unable to load dairy list.")
        dairies = []

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "secretary_dashboard.html",
        dairies=dairies,
        dashboard_stats=dashboard_stats,
        dairy_performance=dairy_performance,
        performance_max_litres=performance_max_litres,
        collection_trend=collection_trend,
        trend_max_litres=trend_max_litres,
        selected_collection_date=selected_collection_date,
        dairy_collection_summaries=dairy_collection_summaries
    )

@app.route("/secretary/dairies")
@login_required
def secretary_dairy_list():

    if current_user.role != "secretary":
        return "Access denied", 403

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("secretary_dashboard"))

    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT
                d.dairy_id,
                d.dairy_code,
                d.dairy_name,
                d.address,
                o.operator_name,
                o.phone,
                COUNT(f.farmer_id) AS total_farmers

            FROM dairies d

            LEFT JOIN operators o
                ON d.dairy_id = o.dairy_id

            LEFT JOIN farmers f
                ON d.dairy_id = f.dairy_id

            WHERE d.created_by_user_id = %s

            GROUP BY
                d.dairy_id,
                d.dairy_code,
                d.dairy_name,
                d.address,
                o.operator_name,
                o.phone

            ORDER BY d.dairy_id DESC
        """, (current_user.id,))

        dairies = cursor.fetchall()

    except Exception as error:
        print("Dairy List Error:", error)
        flash("Unable to load dairy list.")
        dairies = []

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "secretary_dairy_list.html",
        dairies=dairies
    )

@app.route("/secretary/dairy/<int:dairy_id>")
@login_required
def secretary_dairy_details(dairy_id):

    if current_user.role != "secretary":
        return "Access denied", 403

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("secretary_dairy_list"))

    cursor = connection.cursor(dictionary=True)

    try:
        # 1. Get dairy and operator information
        cursor.execute("""
            SELECT
                d.dairy_id,
                d.dairy_code,
                d.dairy_name,
                d.address,
                o.operator_name,
                o.phone,
                o.email
            FROM dairies d
            LEFT JOIN operators o
                ON d.dairy_id = o.dairy_id
            WHERE d.dairy_id = %s
              AND d.created_by_user_id = %s
        """, (dairy_id, current_user.id))

        dairy = cursor.fetchone()

        if not dairy:
            flash("Dairy centre not found.")
            return redirect(url_for("secretary_dairy_list"))

        # 2. Get dairy collection summary
        cursor.execute("""
            SELECT
                COUNT(DISTINCT CASE
                    WHEN dc.status = 'Accepted'
                    THEN dc.farmer_id
                END) AS collecting_farmers,

                COALESCE(SUM(CASE
                    WHEN dc.status = 'Accepted'
                    THEN dc.litres
                    ELSE 0
                END), 0) AS total_litres,

                COALESCE(SUM(CASE
                    WHEN dc.status = 'Accepted'
                    THEN dc.amount
                    ELSE 0
                END), 0) AS total_amount,

                COALESCE(SUM(CASE
                    WHEN dc.status = 'Accepted'
                    AND dc.shift = 'Morning'
                    THEN dc.litres
                    ELSE 0
                END), 0) AS morning_litres,

                COALESCE(SUM(CASE
                    WHEN dc.status = 'Accepted'
                    AND dc.shift = 'Evening'
                    THEN dc.litres
                    ELSE 0
                END), 0) AS evening_litres

            FROM deliveries dc
            INNER JOIN farmers f
                ON dc.farmer_id = f.farmer_id
            WHERE f.dairy_id = %s
        """, (dairy_id,))

        summary = cursor.fetchone()

        # 3. Get farmers assigned to this dairy
        cursor.execute("""
            SELECT
                f.farmer_id,
                f.dairy_farmer_no,
                f.name,
                f.village,
                f.phone,

                COUNT(CASE
                    WHEN d.status = 'Accepted'
                    THEN d.delivery_id
                END) AS total_deliveries,

                COALESCE(SUM(CASE
                    WHEN d.status = 'Accepted'
                    THEN d.litres
                    ELSE 0
                END), 0) AS total_litres,

                COALESCE(SUM(CASE
                    WHEN d.status = 'Accepted'
                    THEN d.amount
                    ELSE 0
                END), 0) AS total_amount

            FROM farmers f

            LEFT JOIN deliveries d
                ON f.farmer_id = d.farmer_id

            WHERE f.dairy_id = %s

            GROUP BY
                f.farmer_id,
                f.dairy_farmer_no,
                f.name,
                f.village,
                f.phone

            ORDER BY f.name ASC
        """, (dairy_id,))

        farmers = cursor.fetchall()

        return render_template(
            "secretary_dairy_details.html",
            dairy=dairy,
            summary=summary,
            farmers=farmers
        )

    except Exception as error:
        print("Dairy Details Error:", error)
        flash("Unable to load dairy details.")
        return redirect(url_for("secretary_dairy_list"))

    finally:
        cursor.close()
        connection.close()


def summarize_collection_records(records):
    accepted_records = [
        record for record in records
        if record["status"] == "Accepted"
    ]
    rejected_records = [
        record for record in records
        if record["status"] == "Rejected"
    ]

    return {
        "total_deliveries": len(records),
        "accepted_deliveries": len(accepted_records),
        "rejected_deliveries": len(rejected_records),
        "total_litres": sum(
            (Decimal(str(record["litres"] or 0)) for record in accepted_records),
            Decimal("0.00")
        ),
        "total_amount": sum(
            (Decimal(str(record["amount"] or 0)) for record in accepted_records),
            Decimal("0.00")
        )
    }


@app.route("/secretary/dairy/<int:dairy_id>/collection-report")
@login_required
def secretary_dairy_collection_detail(dairy_id):
    if current_user.role != "secretary":
        return "Access denied", 403

    selected_collection_date_value = request.args.get(
        "collection_date",
        date.today().isoformat()
    ).strip()
    try:
        selected_collection_date = date.fromisoformat(
            selected_collection_date_value
        )
    except ValueError:
        flash("Please select a valid collection date.", "error")
        return redirect(url_for("secretary_dashboard"))

    selected_shift = request.args.get("shift", "morning").strip().lower()
    if selected_shift not in ("morning", "evening"):
        flash("Please select either the Morning or Evening shift.", "error")
        return redirect(url_for(
            "secretary_dairy_collection_detail",
            dairy_id=dairy_id,
            collection_date=selected_collection_date.isoformat(),
            shift="morning"
        ))

    connection = get_connection()
    if connection is None:
        flash("Database connection failed.", "error")
        return redirect(url_for(
            "secretary_dashboard",
            collection_date=selected_collection_date.isoformat()
        ))

    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT dairy_id, dairy_name, dairy_code, address
            FROM dairies
            WHERE dairy_id = %s
              AND created_by_user_id = %s
        """, (dairy_id, current_user.id))
        dairy = cursor.fetchone()

        if not dairy:
            flash("Dairy centre not found.", "error")
            return redirect(url_for("secretary_dashboard"))

        cursor.execute("""
            SELECT
                d.delivery_id,
                d.delivery_date,
                d.shift,
                d.litres,
                d.fat,
                d.rate_per_litre,
                d.amount,
                d.status,
                d.created_at,
                f.dairy_farmer_no,
                f.name AS farmer_name,
                f.village,
                f.phone,
                COALESCE(o.operator_name, u.username) AS recorded_by
            FROM deliveries d
            JOIN farmers f
                ON d.farmer_id = f.farmer_id
            LEFT JOIN operators o
                ON d.recorded_by = o.user_id
            LEFT JOIN users u
                ON d.recorded_by = u.user_id
            WHERE f.dairy_id = %s
              AND d.delivery_date = %s
              AND d.shift = %s
            ORDER BY f.dairy_farmer_no, f.name, d.delivery_id
        """, (
            dairy_id,
            selected_collection_date,
            selected_shift
        ))
        deliveries = cursor.fetchall()
        summary = summarize_collection_records(deliveries)

    except Exception:
        app.logger.exception("Secretary dairy collection report error")
        flash("Unable to load this dairy collection report.", "error")
        return redirect(url_for(
            "secretary_dashboard",
            collection_date=selected_collection_date.isoformat()
        ))

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "secretary_dairy_collection_detail.html",
        dairy=dairy,
        deliveries=deliveries,
        summary=summary,
        selected_collection_date=selected_collection_date,
        selected_shift=selected_shift
    )
# --------------------------------------------------
# SECRETARY - CREATE DAIRY AND OPERATOR
# --------------------------------------------------





@app.route("/create-dairy-operator", methods=["GET", "POST"])
@login_required
def create_dairy_operator():

    if current_user.role != "secretary":
        return "Access denied", 403

    if request.method == "POST":

        # Get dairy information
        dairy_name = request.form.get("dairy_name", "").strip()
        address = request.form.get("address", "").strip()

        # Get operator information
        operator_name = request.form.get("operator_name", "").strip()
        email = request.form.get("email", "").strip()
        country_code = request.form.get("country_code", "").strip()
        phone_number = request.form.get("phone_number", "").strip()

        # Get login information
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        # ---------------- VALIDATION ----------------

        if not all([
            dairy_name, address, operator_name,
            country_code, phone_number, username,
            password, confirm_password
        ]):
            flash("Please fill in all required fields.", "error")
            return redirect(url_for("create_dairy_operator"))

        if not PERSON_NAME_PATTERN.fullmatch(dairy_name):
            flash(DAIRY_NAME_VALIDATION_MESSAGE, "error")
            return redirect(url_for("create_dairy_operator"))

        if not PERSON_NAME_PATTERN.fullmatch(operator_name):
            flash(
                "Operator name must contain English letters and spaces only.",
                "error"
            )
            return redirect(url_for("create_dairy_operator"))

        if len(username) > 50:
            flash("Username must not exceed 50 characters.", "error")
            return redirect(url_for("create_dairy_operator"))

        if not USERNAME_PATTERN.fullmatch(username):
            flash(USERNAME_VALIDATION_MESSAGE, "error")
            return redirect(url_for("create_dairy_operator"))

        if len(phone_number) != 10 or not phone_number.isdigit():
            flash("Phone number must contain exactly 10 digits.", "error")
            return redirect(url_for("create_dairy_operator"))

        if not re.fullmatch(r"\+?\d{1,4}", country_code):
            flash("Please enter a valid country code.", "error")
            return redirect(url_for("create_dairy_operator"))

        if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            flash("Please enter a valid email address.", "error")
            return redirect(url_for("create_dairy_operator"))

        if password != confirm_password:
            flash("Passwords do not match.", "error")
            return redirect(url_for("create_dairy_operator"))

        if len(password) < 8:
            flash("Password must contain at least 8 characters.", "error")
            return redirect(url_for("create_dairy_operator"))

        phone = country_code + phone_number

        if len(phone) > 16:
            flash("Phone number is too long.", "error")
            return redirect(url_for("create_dairy_operator"))

        connection = None
        cursor = None
        current_step = "Connecting to database"

        try:
            connection = get_connection()
            cursor = connection.cursor()

            connection.start_transaction()

            # Check whether username already exists
            current_step = "Checking username"

            cursor.execute(
                "SELECT user_id FROM users WHERE BINARY username = BINARY %s",
                (username,)
            )

            if cursor.fetchone():
                connection.rollback()
                flash(USERNAME_DUPLICATE_MESSAGE, "error")
                return redirect(url_for("create_dairy_operator"))

            current_step = "Checking dairy name"
            cursor.execute("""
                SELECT dairy_id
                FROM dairies
                WHERE LOWER(TRIM(dairy_name)) = LOWER(%s)
                LIMIT 1
            """, (dairy_name,))

            if cursor.fetchone():
                connection.rollback()
                flash(DAIRY_NAME_DUPLICATE_MESSAGE, "error")
                return redirect(url_for("create_dairy_operator"))

            # Create operator login account
            current_step = "Creating operator login"

            password_hash = generate_password_hash(password)

            cursor.execute("""
                INSERT INTO users
                    (username, password_hash, role, is_active)
                VALUES
                    (%s, %s, 'operator', 1)
            """, (username, password_hash))

            user_id = cursor.lastrowid

            # Create dairy centre
            current_step = "Creating dairy centre"

            temp_dairy_code = "TMP" + uuid.uuid4().hex[:12].upper()

            cursor.execute("""
                INSERT INTO dairies
                    (dairy_code, dairy_name, address, created_by_user_id)
                VALUES
                    (%s, %s, %s, %s)
            """, (
                temp_dairy_code,
                dairy_name,
                address,
                current_user.id
            ))

            dairy_id = cursor.lastrowid

            # Update dairy code
            current_step = "Updating dairy code"

            dairy_code = f"DAI{dairy_id:03d}"

            cursor.execute("""
                UPDATE dairies
                SET dairy_code = %s
                WHERE dairy_id = %s
            """, (dairy_code, dairy_id))

            # Save operator details in the correct table
            current_step = "Saving operator details"

            cursor.execute("""
                INSERT INTO operators
                    (user_id, dairy_id, operator_name, email, phone)
                VALUES
                    (%s, %s, %s, %s, %s)
            """, (
                user_id,
                dairy_id,
                operator_name,
                email if email else None,
                phone
            ))

            # Save all changes
            current_step = "Committing transaction"

            connection.commit()

            flash(
                f"Dairy centre and operator created successfully! Dairy Code: {dairy_code}",
                "success"
            )

            return redirect(url_for("secretary_dashboard"))

        except mysql.connector.Error as e:

            if connection:
                connection.rollback()

            if getattr(e, "errno", None) == 1062 and current_step == "Creating operator login":
                flash(USERNAME_DUPLICATE_MESSAGE, "error")
                return redirect(url_for("create_dairy_operator"))

            if (
                getattr(e, "errno", None) == 1062
                and current_step == "Creating dairy centre"
                and "unique_dairy_name" in str(e)
            ):
                flash(DAIRY_NAME_DUPLICATE_MESSAGE, "error")
                return redirect(url_for("create_dairy_operator"))

            print("\n========== MYSQL DATABASE ERROR ==========")
            print("Failed Step:", current_step)
            print("Error Number:", e.errno)
            print("Error Message:", e.msg)
            print("Full Error:", repr(e))
            print("===========================================\n")

            flash(
                f"Database Error at '{current_step}': {e.msg}",
                "error"
            )

            return redirect(url_for("create_dairy_operator"))

        except Exception as e:

            if connection:
                connection.rollback()

            print("\n========== APPLICATION ERROR ==========")
            print("Failed Step:", current_step)
            print("Error:", repr(e))
            print("=======================================\n")

            flash(
                f"Error at '{current_step}': {str(e)}",
                "error"
            )

            return redirect(url_for("create_dairy_operator"))

        finally:

            if cursor:
                cursor.close()

            if connection and connection.is_connected():
                connection.close()

    return render_template("create_dairy_operator.html")


# --------------------------------------------------
# ADD FARMER
# --------------------------------------------------


@app.route("/add-farmer", methods=["GET", "POST"])
@login_required
def add_farmer():

    if current_user.role != "operator":
        return "Access denied", 403

    form_values = {
        "name": request.form.get("name", "") if request.method == "POST" else "",
        "village": request.form.get("village", "") if request.method == "POST" else "",
        "country_code": request.form.get("country_code", "+91") if request.method == "POST" else "+91",
        "mobile": request.form.get("mobile", "") if request.method == "POST" else "",
        "email": request.form.get("email", "") if request.method == "POST" else "",
        "username": request.form.get("username", "") if request.method == "POST" else ""
    }

    if request.method == "POST":

        name = form_values["name"].strip()
        village = form_values["village"].strip()
        country_code = form_values["country_code"].strip()
        mobile = form_values["mobile"].strip()
        email = form_values["email"].strip()
        username = form_values["username"]
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        country_lengths = {
            "+91": 10,
            "+1": 10,
            "+44": 10,
            "+61": 9,
            "+971": 9
        }

        # Check required fields
        if not all([
            name, village, country_code, mobile,
            email, username, password, confirm_password
        ]):
            flash("Please fill in all fields.", "error")
            return redirect(url_for("add_farmer"))

        if not PERSON_NAME_PATTERN.fullmatch(name):
            flash(
                FARMER_NAME_VALIDATION_MESSAGE,
                "error"
            )
            return redirect(url_for("add_farmer"))

        if not is_letters_only(village, allow_spaces=True):
            flash(
                "Village must contain letters and spaces only.",
                "error"
            )
            return redirect(url_for("add_farmer"))

        # Validate username
        if len(username) > 50 or not USERNAME_PATTERN.fullmatch(username):
            flash(USERNAME_VALIDATION_MESSAGE, "error")
            return redirect(url_for("add_farmer"))

        # Validate email
        email_pattern = (
            r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+"
            r"@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
            r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
        )

        if not re.fullmatch(email_pattern, email):
            flash("Please enter a valid email address.", "error")
            return redirect(url_for("add_farmer"))

        # Validate mobile number
        expected_length = country_lengths.get(country_code)

        if (
            expected_length is None
            or not mobile.isdigit()
            or len(mobile) != expected_length
        ):
            flash("Please enter a valid mobile number.", "error")
            return redirect(url_for("add_farmer"))

        # Validate password
        if len(password) < 8:
            flash(
                "Password must contain at least 8 characters.",
                "error"
            )
            return redirect(url_for("add_farmer"))

        if password != confirm_password:
            flash("Passwords do not match.", "error")
            return redirect(url_for("add_farmer"))

        phone = country_code + mobile

        connection = get_connection()

        if connection is None:
            flash("Database connection failed.", "error")
            return redirect(url_for("add_farmer"))

        cursor = connection.cursor(dictionary=True)

        try:
            connection.start_transaction()

            # 1. Get operator's dairy ID
            cursor.execute("""
                SELECT dairy_id
                FROM operators
                WHERE user_id = %s
            """, (current_user.id,))

            operator = cursor.fetchone()

            if operator is None or operator["dairy_id"] is None:
                connection.rollback()
                flash("Your dairy account was not found.", "error")
                return redirect(url_for("add_farmer"))

            dairy_id = operator["dairy_id"]

            cursor.execute("""
                SELECT dairy_id
                FROM dairies
                WHERE dairy_id = %s
                FOR UPDATE
            """, (dairy_id,))
            if cursor.fetchone() is None:
                connection.rollback()
                flash("Your dairy account was not found.", "error")
                return redirect(url_for("add_farmer"))

            # 2. Check duplicate username across all roles
            cursor.execute("""
                SELECT user_id
                FROM users
                WHERE BINARY username = BINARY %s
                LIMIT 1
            """, (username,))

            if cursor.fetchone():
                connection.rollback()
                flash(USERNAME_DUPLICATE_MESSAGE, "error")
                return redirect(url_for("add_farmer"))

            # 3. Check duplicate mobile number
            cursor.execute("""
                SELECT farmer_id
                FROM farmers
                WHERE phone = %s
                LIMIT 1
            """, (phone,))

            if cursor.fetchone():
                connection.rollback()
                flash(
                    "This mobile number is already registered with another farmer.",
                    "error"
                )
                return redirect(url_for("add_farmer"))

            # 4. Check duplicate email
            cursor.execute("""
                SELECT farmer_id
                FROM farmers
                WHERE LOWER(TRIM(email)) = LOWER(TRIM(%s))
                LIMIT 1
            """, (email,))

            if cursor.fetchone():
                connection.rollback()
                flash(
                    "This email address is already registered with another farmer.",
                    "error"
                )
                return redirect(url_for("add_farmer"))

            dairy_farmer_no = next_dairy_farmer_number(cursor, dairy_id)

            # 5. Create farmer login account
            password_hash = generate_password_hash(password)

            cursor.execute("""
                INSERT INTO users
                    (username, password_hash, role, is_active)
                VALUES
                    (%s, %s, 'farmer', 1)
            """, (username, password_hash))

            user_id = cursor.lastrowid

            # 6. Save farmer details
            cursor.execute("""
                INSERT INTO farmers
                    (user_id, dairy_farmer_no, name, village, phone, email, dairy_id)
                VALUES
                    (%s, %s, %s, %s, %s, %s, %s)
            """, (
                user_id,
                dairy_farmer_no,
                name,
                village,
                phone,
                email,
                dairy_id
            ))

            # 7. Commit transaction
            connection.commit()

            flash(
                f"Farmer added successfully! Farmer ID: {dairy_farmer_no}",
                "success"
            )

            return redirect(url_for("view_farmers"))

        except Exception as error:
            connection.rollback()

            # Handle duplicate username even if another request
            # creates it at the same time.
            if (
                getattr(error, "errno", None) == 1062
                and "username" in str(error).lower()
            ):
                flash(USERNAME_DUPLICATE_MESSAGE, "error")
            else:
                app.logger.exception("Add Farmer Error: %s", error)
                flash("Unable to add farmer. Please try again.", "error")

        finally:
            cursor.close()
            connection.close()

    return render_template(
        "add_farmer.html",
        form_values=form_values
    )


@app.route("/check-username")
@login_required
def check_username():

    if current_user.role not in ("operator", "secretary"):
        return jsonify({"error": "Access denied"}), 403

    username = request.args.get("username", "")

    if not username:
        return jsonify({"exists": False})

    if not USERNAME_PATTERN.fullmatch(username):
        return jsonify({
            "exists": False,
            "error": USERNAME_VALIDATION_MESSAGE
        }), 400

    connection = get_connection()

    if connection is None:
        return jsonify({"error": "Database connection failed"}), 500

    cursor = connection.cursor(dictionary=True)

    try:
        exclude_current_operator = (
            current_user.role == "operator"
            and request.args.get("exclude_current_user") == "true"
        )
        query = """
            SELECT user_id
            FROM users
            WHERE BINARY username = BINARY %s
        """
        params = [username]
        if exclude_current_operator:
            query += " AND user_id <> %s"
            params.append(current_user.id)
        query += " LIMIT 1"
        cursor.execute(query, tuple(params))

        exists = cursor.fetchone() is not None

        return jsonify({"exists": exists})

    finally:
        cursor.close()
        connection.close()


@app.route("/check-dairy-name")
@login_required
def check_dairy_name():

    if current_user.role != "secretary":
        return jsonify({"error": "Access denied"}), 403

    dairy_name = request.args.get("dairy_name", "").strip()

    if not dairy_name:
        return jsonify({"exists": False})

    if (
        len(dairy_name) > 150
        or not PERSON_NAME_PATTERN.fullmatch(dairy_name)
    ):
        return jsonify({"error": DAIRY_NAME_VALIDATION_MESSAGE}), 400

    connection = get_connection()

    if connection is None:
        return jsonify({"error": "Database connection failed"}), 500

    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT dairy_id
            FROM dairies
            WHERE LOWER(TRIM(dairy_name)) = LOWER(%s)
            LIMIT 1
        """, (dairy_name,))

        return jsonify({"exists": cursor.fetchone() is not None})

    finally:
        cursor.close()
        connection.close()



@app.route("/reset-farmer-password", methods=["GET", "POST"])
@login_required
def reset_farmer_password():

    if current_user.role != "operator":
        return "Access denied", 403

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("operator_dashboard"))

    cursor = connection.cursor()

    try:

        # Get the logged-in operator's dairy.
        cursor.execute("""
            SELECT dairy_id
            FROM operators
            WHERE user_id = %s
        """, (current_user.id,))

        operator = cursor.fetchone()

        if operator is None:
            flash("No dairy is assigned to this operator.")
            return redirect(url_for("operator_dashboard"))

        dairy_id = operator[0]

        if request.method == "POST":

            farmer_id = request.form.get("farmer_id", "").strip()
            new_password = request.form.get("new_password", "")
            confirm_password = request.form.get("confirm_password", "")

            if not farmer_id or not new_password or not confirm_password:
                flash("Please fill in all fields.")
                return redirect(url_for("reset_farmer_password"))

            if not farmer_id.isdigit():
                flash("Please enter a valid Farmer ID.")
                return redirect(url_for("reset_farmer_password"))

            if len(new_password) < 8:
                flash("Password must contain at least 8 characters.")
                return redirect(url_for("reset_farmer_password"))

            if new_password != confirm_password:
                flash("Passwords do not match.")
                return redirect(url_for("reset_farmer_password"))

            # Check that the farmer belongs to this operator's dairy.
            cursor.execute("""
                SELECT f.user_id
                FROM farmers f
                JOIN users u ON f.user_id = u.user_id
                WHERE f.dairy_farmer_no = %s
                  AND f.dairy_id = %s
                  AND u.role = 'farmer'
            """, (int(farmer_id), dairy_id))

            farmer = cursor.fetchone()

            if farmer is None:
                flash(
                    "Farmer not found under your dairy. "
                    "You cannot reset this farmer's password."
                )
                return redirect(url_for("reset_farmer_password"))

            user_id = farmer[0]

            password_hash = generate_password_hash(new_password)

            cursor.execute("""
                UPDATE users
                SET password_hash = %s
                WHERE user_id = %s
                  AND role = 'farmer'
            """, (password_hash, user_id))

            if cursor.rowcount == 0:
                connection.rollback()
                flash("Farmer login account not found.")
                return redirect(url_for("reset_farmer_password"))

            connection.commit()

            flash("Farmer password reset successfully!")
            return redirect(url_for("reset_farmer_password"))

    except Exception as error:
        connection.rollback()
        print("Password Reset Error:", error)
        flash("Unable to reset password. Please try again.")

    finally:
        cursor.close()
        connection.close()

    return render_template("reset_farmer_password.html")


@app.route("/deactivate-farmer", methods=["GET", "POST"])
@login_required
def deactivate_farmer():

    if current_user.role != "operator":
        return "Access denied", 403

    if request.method == "GET":
        return redirect(url_for("view_farmers"))

    farmer_id = request.form.get("farmer_id", "").strip()
    action = request.form.get("action", "").strip()

    if not farmer_id.isdigit():
        flash("Please select a valid farmer.")
        return redirect(url_for("view_farmers"))

    if action not in ["deactivate", "reactivate"]:
        flash("Invalid account action.")
        return redirect(url_for("view_farmers"))

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("view_farmers"))

    cursor = connection.cursor(dictionary=True)

    try:
        # Find the farmer's login account
        cursor.execute("""
            SELECT
                f.farmer_id,
                f.dairy_farmer_no,
                f.name,
                u.user_id,
                u.is_active
            FROM farmers f
            JOIN users u ON f.user_id = u.user_id
            WHERE f.farmer_id = %s
              AND u.role = 'farmer'
        """, (int(farmer_id),))

        farmer = cursor.fetchone()

        if farmer is None:
            flash("Farmer account not found.")
            return redirect(url_for("view_farmers"))

        new_status = 0 if action == "deactivate" else 1

        # Check current account status
        if int(farmer["is_active"]) == new_status:
            flash("Farmer account already has this status.")
            return redirect(url_for("view_farmers"))

        # Update account status
        cursor.execute("""
            UPDATE users
            SET is_active = %s
            WHERE user_id = %s
              AND role = 'farmer'
        """, (new_status, farmer["user_id"]))

        connection.commit()

        if action == "deactivate":
            flash(f"{farmer['name']} account deactivated successfully!")
        else:
            flash(f"{farmer['name']} account reactivated successfully!")

    except Exception as error:
        connection.rollback()
        print("Farmer Account Status Error:", error)
        flash("Unable to update farmer account. Please try again.")

    finally:
        cursor.close()
        connection.close()

    return redirect(url_for("view_farmers"))


# --------------------------------------------------
# VIEW FARMERS
# --------------------------------------------------




@app.route("/view-farmers")
@login_required
def view_farmers():
    if current_user.role not in ["operator", "secretary"]:
        return "Access denied", 403

    search = request.args.get("search", "").strip()
    selected_dairy_id = request.args.get("dairy_id", type=int)
    dairies = []
    selected_dairy = None
    farmers = []
    total_farmers = 0
    current_period = None
    previous_period = None
    period_totals = None

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("operator_dashboard"))

    cursor = connection.cursor(dictionary=True)

    try:
        if current_user.role == "operator":
            cursor.execute("""
                SELECT d.dairy_id, d.dairy_name, d.dairy_code
                FROM operators o
                JOIN dairies d ON d.dairy_id = o.dairy_id
                WHERE o.user_id = %s
            """, (current_user.id,))
            selected_dairy = cursor.fetchone()
            if selected_dairy:
                selected_dairy_id = selected_dairy["dairy_id"]
            else:
                flash("Operator dairy details not found.", "error")
        else:
            cursor.execute("""
                SELECT dairy_id, dairy_name, dairy_code
                FROM dairies
                WHERE created_by_user_id = %s
                ORDER BY dairy_name
            """, (
                current_user.id,
            ))
            dairies = cursor.fetchall()
            if selected_dairy_id:
                selected_dairy = next(
                    (
                        dairy for dairy in dairies
                        if dairy["dairy_id"] == selected_dairy_id
                    ),
                    None
                )
                if not selected_dairy:
                    flash("Selected dairy was not found.", "error")
                    selected_dairy_id = None

        if selected_dairy:
            current_period = get_active_payment_period(
                cursor,
                selected_dairy_id
            )
            previous_period = latest_completed_period(date.today())

            cursor.execute("""
                SELECT COUNT(*) AS total_farmers
                FROM farmers f
                JOIN users u ON f.user_id = u.user_id
                WHERE u.role = 'farmer'
                  AND f.dairy_id = %s
            """, (selected_dairy_id,))
            total_farmers = cursor.fetchone()["total_farmers"]

            cursor.execute("""
                SELECT
                    f.farmer_id,
                    f.dairy_farmer_no,
                    f.name,
                    f.village,
                    f.address,
                    f.phone,
                    f.email,
                    f.created_at,
                    u.username,
                    u.is_active,
                    d.dairy_name,
                    d.dairy_code
                FROM farmers f
                JOIN users u ON f.user_id = u.user_id
                JOIN dairies d ON f.dairy_id = d.dairy_id
                WHERE u.role = 'farmer'
                  AND f.dairy_id = %s
                  AND (
                      f.name LIKE %s
                      OR CAST(f.dairy_farmer_no AS CHAR) = %s
                  )
                ORDER BY f.dairy_farmer_no
            """, (
                selected_dairy_id,
                f"%{search}%",
                search
            ))
            farmers = cursor.fetchall()

            cursor.execute("""
                SELECT
                    COALESCE(SUM(CASE
                        WHEN status = 'Accepted'
                         AND delivery_date BETWEEN %s AND %s
                        THEN amount ELSE 0
                    END), 0) AS current_amount,
                    COALESCE(SUM(CASE
                        WHEN status = 'Accepted'
                         AND delivery_date BETWEEN %s AND %s
                        THEN amount ELSE 0
                    END), 0) AS previous_amount
                FROM deliveries d
                JOIN farmers f ON f.farmer_id = d.farmer_id
                WHERE f.dairy_id = %s
            """, (
                current_period[0],
                current_period[1],
                previous_period[0],
                previous_period[1],
                selected_dairy_id
            ))
            period_totals = cursor.fetchone()

            if farmers:
                farmer_ids = [farmer["farmer_id"] for farmer in farmers]
                placeholders = ",".join(["%s"] * len(farmer_ids))
                cursor.execute(f"""
                    SELECT
                        farmer_id,
                        COALESCE(SUM(CASE
                            WHEN status = 'Accepted'
                             AND delivery_date BETWEEN %s AND %s
                            THEN amount ELSE 0
                        END), 0) AS current_amount,
                        COALESCE(SUM(CASE
                            WHEN status = 'Accepted'
                             AND delivery_date BETWEEN %s AND %s
                            THEN amount ELSE 0
                        END), 0) AS previous_amount
                    FROM deliveries
                    WHERE farmer_id IN ({placeholders})
                    GROUP BY farmer_id
                """, tuple([
                    current_period[0],
                    current_period[1],
                    previous_period[0],
                    previous_period[1]
                ] + farmer_ids))
                collection_totals = {
                    row["farmer_id"]: row
                    for row in cursor.fetchall()
                }

                cursor.execute(f"""
                    SELECT
                        ps.statement_id,
                        ps.farmer_id,
                        ps.period_start,
                        ps.period_end,
                        ps.status,
                        ps.net_payable,
                        COALESCE(p.total_paid, 0) AS total_paid,
                        COALESCE(a.pending_amount, 0) AS pending_operator_amount
                    FROM payment_statements ps
                    LEFT JOIN (
                        SELECT statement_id, SUM(amount_paid) AS total_paid
                        FROM payments
                        GROUP BY statement_id
                    ) p ON p.statement_id = ps.statement_id
                    LEFT JOIN (
                        SELECT statement_id, SUM(amount_allocated) AS pending_amount
                        FROM operator_payment_transfer_allocations
                        WHERE distributed_at IS NULL
                        GROUP BY statement_id
                    ) a ON a.statement_id = ps.statement_id
                    WHERE ps.farmer_id IN ({placeholders})
                      AND (
                          (ps.period_start = %s AND ps.period_end = %s)
                          OR
                          (ps.period_start = %s AND ps.period_end = %s)
                      )
                    ORDER BY ps.statement_id DESC
                """, tuple(
                    farmer_ids + [
                        current_period[0],
                        current_period[1],
                        previous_period[0],
                        previous_period[1]
                    ]
                ))
                statement_rows = cursor.fetchall()
                period_statements = {}
                for statement in statement_rows:
                    period_key = (
                        statement["farmer_id"],
                        statement["period_start"],
                        statement["period_end"]
                    )
                    period_statements.setdefault(period_key, statement)

                for farmer in farmers:
                    totals = collection_totals.get(farmer["farmer_id"], {})
                    farmer["current_amount"] = totals.get(
                        "current_amount",
                        Decimal("0")
                    )
                    farmer["previous_amount"] = totals.get(
                        "previous_amount",
                        Decimal("0")
                    )
                    for label, period, amount in (
                        ("current", current_period, farmer["current_amount"]),
                        ("previous", previous_period, farmer["previous_amount"])
                    ):
                        statement = period_statements.get((
                            farmer["farmer_id"],
                            period[0],
                            period[1]
                        ))
                        if statement:
                            paid = Decimal(str(statement["total_paid"]))
                            pending_operator = Decimal(
                                str(statement["pending_operator_amount"])
                            )
                            net_payable = Decimal(str(statement["net_payable"]))
                            if statement["status"] == "Paid" or (
                                net_payable > 0 and paid >= net_payable
                            ):
                                status = "Paid"
                            elif pending_operator > 0:
                                status = "Pending Distribution"
                            elif paid > 0:
                                status = "Partially Paid"
                            elif statement["status"] == "Draft":
                                status = "Under Process"
                            else:
                                status = statement["status"]
                        elif label == "current":
                            status = "Under Process"
                        elif amount > 0:
                            status = "Not Generated"
                        else:
                            status = "No Collection"
                        farmer[f"{label}_status"] = status

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "view_farmers.html",
        farmers=farmers,
        total_farmers=total_farmers,
        search=search,
        dairies=dairies,
        selected_dairy=selected_dairy,
        selected_dairy_id=selected_dairy_id,
        current_period=current_period,
        previous_period=previous_period,
        period_totals=period_totals
    )


@app.route("/farmer/<int:farmer_id>/collection-records")
@login_required
def farmer_collection_records(farmer_id):
    if current_user.role not in ["operator", "secretary"]:
        return "Access denied", 403

    connection = get_connection()
    if connection is None:
        flash("Database connection failed.", "error")
        return redirect(url_for("view_farmers"))

    cursor = connection.cursor(dictionary=True)
    try:
        if current_user.role == "secretary":
            cursor.execute("""
                SELECT
                    f.farmer_id,
                    f.dairy_farmer_no,
                    f.name,
                    f.village,
                    d.dairy_id,
                    d.dairy_name,
                    d.dairy_code
                FROM farmers f
                JOIN dairies d ON d.dairy_id = f.dairy_id
                WHERE f.farmer_id = %s
                  AND d.created_by_user_id = %s
            """, (farmer_id, current_user.id))
        else:
            cursor.execute("""
                SELECT
                    f.farmer_id,
                    f.dairy_farmer_no,
                    f.name,
                    f.village,
                    d.dairy_id,
                    d.dairy_name,
                    d.dairy_code
                FROM farmers f
                JOIN dairies d ON d.dairy_id = f.dairy_id
                JOIN operators o ON o.dairy_id = d.dairy_id
                WHERE f.farmer_id = %s
                  AND o.user_id = %s
            """, (farmer_id, current_user.id))

        farmer = cursor.fetchone()
        if not farmer:
            flash("Farmer not found in your dairy.", "error")
            return redirect(url_for("view_farmers"))

        cursor.execute("""
            SELECT
                d.delivery_id,
                f.farmer_id,
                f.dairy_farmer_no,
                f.name AS farmer_name,
                d.delivery_date,
                d.shift,
                d.litres,
                d.fat,
                d.rate_per_litre,
                d.amount,
                d.status
            FROM deliveries d
            JOIN farmers f ON f.farmer_id = d.farmer_id
            WHERE d.farmer_id = %s
            ORDER BY d.delivery_date DESC, d.delivery_id DESC
        """, (farmer_id,))
        records = cursor.fetchall()

        return render_template(
            "farmer_collection_records.html",
            farmer=farmer,
            records=records
        )
    finally:
        cursor.close()
        connection.close()


@app.route("/edit-farmer/<int:farmer_id>", methods=["GET", "POST"])
@login_required
def edit_farmer(farmer_id):
    if current_user.role != "operator":
        return "Access denied", 403

    if farmer_id <= 0:
        return "Farmer not found", 404

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.", "error")
        return redirect(url_for("view_farmers"))

    cursor = connection.cursor(dictionary=True)
    farmer = None
    form_values = {}
    errors = {}
    selected_country_code = ""
    mobile = ""
    country_codes = [
        ("", "No country code (existing number)"),
        ("+91", "India (+91)"),
        ("+1", "USA / Canada (+1)"),
        ("+44", "United Kingdom (+44)"),
        ("+61", "Australia (+61)"),
        ("+971", "UAE (+971)")
    ]
    valid_country_codes = {code for code, _ in country_codes}

    def render_edit_form(status=200):
        return render_template(
            "edit_farmer.html",
            farmer=farmer,
            form_values=form_values,
            errors=errors,
            country_codes=country_codes,
            selected_country_code=selected_country_code,
            mobile=mobile
        ), status

    try:
        connection.start_transaction()

        cursor.execute("""
            SELECT dairy_id
            FROM operators
            WHERE user_id = %s
        """, (current_user.id,))

        operator = cursor.fetchone()

        if operator is None or operator["dairy_id"] is None:
            connection.rollback()
            flash("Operator dairy details not found.", "error")
            return redirect(url_for("view_farmers"))

        dairy_id = operator["dairy_id"]

        farmer_query = """
            SELECT
                f.farmer_id,
                f.dairy_farmer_no,
                f.user_id,
                f.name,
                f.address,
                f.phone,
                f.email,
                f.created_at,
                u.username
            FROM farmers f
            JOIN users u ON f.user_id = u.user_id
            WHERE f.farmer_id = %s
              AND f.dairy_id = %s
              AND u.role = 'farmer'
        """

        if request.method == "POST":
            farmer_query += " FOR UPDATE"

        cursor.execute(farmer_query, (farmer_id, dairy_id))
        farmer = cursor.fetchone()

        if farmer is None:
            connection.rollback()
            flash("Farmer not found in your dairy.", "error")
            return redirect(url_for("view_farmers"))

        existing_phone = farmer["phone"] or ""
        selected_country_code = next(
            (
                code
                for code, _ in sorted(
                    country_codes,
                    key=lambda item: len(item[0]),
                    reverse=True
                )
                if code and existing_phone.startswith(code)
            ),
            ""
        )
        existing_country_code = selected_country_code
        mobile = (
            existing_phone[len(selected_country_code):]
            if selected_country_code
            else existing_phone
        )
        form_values = {
            "name": farmer["name"] or "",
            "username": farmer["username"] or "",
            "address": farmer["address"] or "",
            "email": farmer["email"] or "",
            "country_code": selected_country_code,
            "mobile": mobile
        }

        if request.method == "GET":
            connection.commit()
            return render_edit_form()

        form_values = {
            "name": request.form.get("name", "").strip(),
            "username": request.form.get("username", ""),
            "address": request.form.get("address", "").strip(),
            "email": request.form.get("email", "").strip(),
            "country_code": request.form.get("country_code", ""),
            "mobile": request.form.get("mobile", "").strip()
        }
        selected_country_code = form_values["country_code"]
        mobile = form_values["mobile"]
        errors = {}

        name = form_values["name"]
        username = form_values["username"]
        address = form_values["address"]
        email = form_values["email"]
        country_code = form_values["country_code"]

        if (
            not name
            or len(name) > 100
            or not PERSON_NAME_PATTERN.fullmatch(name)
        ):
            errors["name"] = FARMER_NAME_VALIDATION_MESSAGE

        original_username = farmer["username"] or ""
        if len(username) > 50 or not USERNAME_PATTERN.fullmatch(username):
            errors["username"] = USERNAME_VALIDATION_MESSAGE

        if (
            country_code not in valid_country_codes
            or (not country_code and existing_country_code)
        ):
            errors["phone"] = "Select a valid country code."

        if not re.fullmatch(r"[0-9]{10}", mobile):
            errors["phone"] = "Enter exactly 10 digits for the selected country code."

        if (
            address
            and (
                len(address) > 255
                or not FARMER_ADDRESS_PATTERN.fullmatch(address)
            )
        ):
            errors["address"] = (
                "Address may contain letters, numbers, spaces, commas, "
                "periods, apostrophes, #, /, parentheses, ampersands and hyphens."
            )

        email_pattern = (
            r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+"
            r"@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
            r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$"
        )
        if email and (
            len(email) > 150
            or not re.fullmatch(email_pattern, email)
        ):
            errors["email"] = "Please enter a valid email address."

        if errors:
            connection.rollback()
            return render_edit_form(400)

        phone = country_code + mobile

        if username != original_username:
            cursor.execute("""
                SELECT user_id
                FROM users
                WHERE BINARY username = BINARY %s
                  AND user_id <> %s
                LIMIT 1
            """, (username, farmer["user_id"]))

            if cursor.fetchone():
                errors["username"] = USERNAME_DUPLICATE_MESSAGE

        if email:
            cursor.execute("""
                SELECT farmer_id
                FROM farmers
                WHERE LOWER(TRIM(email)) = LOWER(TRIM(%s))
                  AND farmer_id <> %s
                LIMIT 1
            """, (email, farmer_id))

            if cursor.fetchone():
                errors["email"] = (
                    "This email address is already registered with another farmer."
                )

        if phone != existing_phone:
            cursor.execute("""
                SELECT farmer_id
                FROM farmers
                WHERE phone = %s
                  AND farmer_id <> %s
                LIMIT 1
            """, (phone, farmer_id))

            if cursor.fetchone():
                errors["phone"] = (
                    "This phone number is already registered with another farmer."
                )

        if errors:
            connection.rollback()
            return render_edit_form(409)

        if username != original_username:
            cursor.execute("""
                UPDATE users
                SET username = %s
                WHERE user_id = %s
                  AND role = 'farmer'
            """, (username, farmer["user_id"]))

        cursor.execute("""
            UPDATE farmers
            SET name = %s,
                address = %s,
                phone = %s,
                email = %s
            WHERE farmer_id = %s
              AND user_id = %s
              AND dairy_id = %s
        """, (
            name,
            address or None,
            phone,
            email or None,
            farmer_id,
            farmer["user_id"],
            dairy_id
        ))

        connection.commit()
        flash("Farmer details updated successfully.", "success")
        return redirect(url_for("view_farmers"))

    except Exception as error:
        connection.rollback()

        if getattr(error, "errno", None) == 1062 and farmer is not None:
            errors["username"] = USERNAME_DUPLICATE_MESSAGE
            return render_edit_form(409)

        app.logger.exception("Edit Farmer Error (farmer_id=%s)", farmer_id)
        flash("Unable to update farmer details. Please try again.", "error")
        return redirect(url_for("view_farmers"))

    finally:
        cursor.close()
        connection.close()


# --------------------------------------------------
# RECORD MILK DELIVERY
# --------------------------------------------------



@app.route("/record-delivery", methods=["GET", "POST"])
@login_required
def record_delivery():

    if current_user.role != "operator":
        return "Access denied", 403

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.", "error")
        return redirect(url_for("operator_dashboard"))

    cursor = connection.cursor(dictionary=True)

    try:

        today_date = date.today().isoformat()

        # Get the dairy assigned to the logged-in operator.
        cursor.execute("""
            SELECT dairy_id
            FROM operators
            WHERE user_id = %s
        """, (current_user.id,))

        operator = cursor.fetchone()

        if not operator or operator["dairy_id"] is None:
            flash("No dairy is assigned to this operator.", "error")
            return redirect(url_for("operator_dashboard"))

        dairy_id = operator["dairy_id"]
        period_start, period_end = get_active_payment_period(cursor, dairy_id)
        if date.today() < period_start:
            today_date = period_start.isoformat()

        if request.method == "POST":

            try:
                farmer_id = int(request.form.get("farmer_id", ""))

                litres = Decimal(
                    request.form.get("litres", "")
                )

                fat = Decimal(
                    request.form.get("fat", "")
                )

                delivery_date = date.fromisoformat(
                    request.form.get("delivery_date", "")
                )

                shift = request.form.get(
                    "shift", ""
                ).strip().capitalize()

            except (ValueError, TypeError, InvalidOperation):
                flash("Please enter valid delivery details.", "error")
                return redirect(url_for("record_delivery"))

            # Validate numeric values.
            if not litres.is_finite() or not fat.is_finite():
                flash("Please enter valid numeric values.", "error")
                return redirect(url_for("record_delivery"))

            if farmer_id <= 0:
                flash("Please select a valid farmer.", "error")
                return redirect(url_for("record_delivery"))

            if litres <= 0:
                flash("Litres must be greater than zero.", "error")
                return redirect(url_for("record_delivery"))

            if fat < 0 or fat > 9:
                flash("Fat percentage must be between 0 and 9.", "error")
                return redirect(url_for("record_delivery"))

            if shift not in ["Morning", "Evening"]:
                flash("Please select a valid shift.", "error")
                return redirect(url_for("record_delivery"))

            # Verify that the farmer belongs to this operator's dairy.
            cursor.execute("""
                SELECT f.farmer_id
                FROM farmers f
                JOIN users u ON f.user_id = u.user_id
                WHERE f.dairy_farmer_no = %s
                  AND f.dairy_id = %s
                  AND u.is_active = 1
                  AND u.role = 'farmer'
            """, (farmer_id, dairy_id))

            farmer = cursor.fetchone()
            if farmer is None:
                flash(
                    "Selected farmer does not belong to your dairy or is deactivated.",
                    "error"
                )
                return redirect(url_for("record_delivery"))

            farmer_id = farmer["farmer_id"]

            delivery_period = get_payment_period(delivery_date)
            cursor.execute("""
                SELECT 1
                FROM payment_period_closures
                WHERE dairy_id = %s
                  AND period_start = %s
                  AND period_end = %s
                LIMIT 1
            """, (dairy_id, delivery_period[0], delivery_period[1]))
            if cursor.fetchone():
                flash(
                    "This payment period has been finalized and is closed to new deliveries.",
                    "error"
                )
                return redirect(url_for("record_delivery"))

            # Calculate milk rate.
            rate_per_fat = Decimal("8.00")

            rate_per_litre = (
                fat * rate_per_fat
            ).quantize(
                Decimal("0.01"),
                rounding=ROUND_HALF_UP
            )

            # Determine accepted or rejected milk.
            if fat < Decimal("3.0"):
                status = "Rejected"
                amount = Decimal("0.00")

            else:
                status = "Accepted"

                amount = (
                    litres * rate_per_litre
                ).quantize(
                    Decimal("0.01"),
                    rounding=ROUND_HALF_UP
                )

            # Prevent duplicate delivery for the same farmer,
            # date and shift.
            cursor.execute("""
                SELECT delivery_id
                FROM deliveries
                WHERE farmer_id = %s
                  AND delivery_date = %s
                  AND shift = %s
            """, (farmer_id, delivery_date, shift))

            if cursor.fetchone():
                flash(
                    "Delivery already recorded for this farmer and shift.",
                    "error"
                )
                return redirect(url_for("record_delivery"))

            # Save delivery.
            cursor.execute("""
                INSERT INTO deliveries
                (
                    farmer_id,
                    delivery_date,
                    shift,
                    litres,
                    fat,
                    rate_per_fat,
                    rate_per_litre,
                    amount,
                    status,
                    recorded_by
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                farmer_id,
                delivery_date,
                shift,
                litres,
                fat,
                rate_per_fat,
                rate_per_litre,
                amount,
                status,
                current_user.id
            ))

            delivery_id = cursor.lastrowid

            # Create farmer notification.
            notification_message = (
                f"Your milk delivery for "
                f"{delivery_date.strftime('%d/%m/%Y')} "
                f"({shift}) has been recorded. "
                f"Litres: {litres}, "
                f"Fat: {fat}%, "
                f"Amount: ₹{amount}, "
                f"Status: {status}."
            )

            cursor.execute("""
                INSERT INTO farmer_notifications
                (
                    farmer_id,
                    delivery_id,
                    message
                )
                VALUES (%s, %s, %s)
            """, (
                farmer_id,
                delivery_id,
                notification_message
            ))

            # Save delivery and notification together.
            connection.commit()

            flash(
                f"Delivery recorded successfully! Status: {status}",
                "success"
            )

            return redirect(url_for(
                "record_delivery",
                collection_date=delivery_date.isoformat(),
                collection_shift=shift.lower()
            ))

        # GET: Load only active farmers belonging to this dairy.
        cursor.execute("""
            SELECT
                f.farmer_id,
                f.dairy_farmer_no,
                f.name,
                f.village
            FROM farmers f
            JOIN users u ON f.user_id = u.user_id
            WHERE f.dairy_id = %s
              AND u.is_active = 1
              AND u.role = 'farmer'
            ORDER BY f.name
        """, (dairy_id,))

        farmers = cursor.fetchall()

        selected_collection_date = request.args.get(
            "collection_date",
            today_date
        ).strip()
        try:
            selected_collection_date = date.fromisoformat(
                selected_collection_date
            )
        except ValueError:
            flash("Please select a valid collection date.", "error")
            selected_collection_date = date.fromisoformat(today_date)

        default_collection_shift = (
            "morning" if datetime.now().hour < 12 else "evening"
        )
        selected_collection_shift = request.args.get(
            "collection_shift",
            default_collection_shift
        ).strip().lower()
        if selected_collection_shift not in ("morning", "evening"):
            flash("Please select a valid collection shift.", "error")
            selected_collection_shift = default_collection_shift

        cursor.execute("""
            SELECT
                f.dairy_farmer_no,
                f.name AS farmer_name,
                d.litres,
                d.fat,
                d.amount
            FROM deliveries d
            JOIN farmers f
                ON d.farmer_id = f.farmer_id
            WHERE f.dairy_id = %s
              AND d.delivery_date = %s
              AND d.shift = %s
            ORDER BY f.dairy_farmer_no, f.name, d.delivery_id
        """, (
            dairy_id,
            selected_collection_date,
            selected_collection_shift.capitalize()
        ))
        collection_records = cursor.fetchall()

    except Exception as error:
        connection.rollback()

        app.logger.exception(
            "Delivery Error: %s", error
        )

        flash("Unable to process milk delivery.", "error")
        return redirect(url_for("operator_dashboard"))

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "record_delivery.html",
        farmers=farmers,
        today_date=today_date,
        selected_collection_date=selected_collection_date,
        selected_collection_shift=selected_collection_shift,
        collection_records=collection_records
    )


# --------------------------------------------------
# DAILY COLLECTION REPORT
# --------------------------------------------------




@app.route("/daily-report")
@login_required
def daily_report():

    # Allow Operator and Secretary
    if current_user.role not in ["operator", "secretary"]:
        return "Access denied", 403

    today = date.today()
    from_date = request.args.get("from_date", today.isoformat()).strip()
    to_date = request.args.get("to_date", today.isoformat()).strip()

    try:
        selected_from_date = date.fromisoformat(from_date)
        selected_to_date = date.fromisoformat(to_date)
    except ValueError:
        flash("Please select valid from and to dates.")
        return redirect(url_for("daily_report"))

    if selected_from_date > selected_to_date:
        flash("From date cannot be after to date.")
        return redirect(url_for("daily_report"))

    selected_shift = request.args.get("shift", "").strip().lower()
    if selected_shift not in ("", "morning", "evening"):
        flash("Please select a valid shift.")
        return redirect(url_for("daily_report"))

    selected_dairy_id = request.args.get("dairy_id", "").strip()

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("home"))

    cursor = connection.cursor(dictionary=True)

    try:
        dairies = []
        dairy_summaries = []
        dairy_id = None

        # Get dairy access
        if current_user.role == "operator":

            cursor.execute("""
                SELECT dairy_id
                FROM operators
                WHERE user_id = %s
            """, (current_user.id,))

            operator = cursor.fetchone()

            if not operator:
                flash("No dairy is assigned to this operator.")
                return redirect(url_for("operator_dashboard"))

            dairy_id = operator["dairy_id"]

        else:
            cursor.execute("""
                SELECT dairy_id, dairy_name
                FROM dairies
                WHERE created_by_user_id = %s
                ORDER BY dairy_name
            """, (current_user.id,))

            dairies = cursor.fetchall()

            if selected_dairy_id:
                try:
                    selected_dairy_id = int(selected_dairy_id)
                except ValueError:
                    flash("Invalid dairy selection.")
                    return redirect(url_for("daily_report"))

                if not any(
                    d["dairy_id"] == selected_dairy_id
                    for d in dairies
                ):
                    flash("Selected dairy was not found.")
                    return redirect(url_for("daily_report"))

                dairy_id = selected_dairy_id

        # Build report condition
        condition = ""
        params = [selected_from_date, selected_to_date]

        if dairy_id is not None:
            condition = " AND f.dairy_id = %s"
            params.append(dairy_id)
        elif current_user.role == "secretary":
            condition = """
                AND f.dairy_id IN (
                    SELECT dairy_id
                    FROM dairies
                    WHERE created_by_user_id = %s
                )
            """
            params.append(current_user.id)

        if selected_shift:
            condition += " AND d.shift = %s"
            params.append(selected_shift)

        # Overall daily summary
        cursor.execute("""
            SELECT
                COUNT(d.delivery_id) AS total_deliveries,

                COALESCE(SUM(
                    CASE
                        WHEN d.status = 'Accepted'
                        THEN d.litres ELSE 0
                    END
                ), 0) AS accepted_litres,

                COALESCE(SUM(
                    CASE
                        WHEN d.status = 'Rejected'
                        THEN d.litres ELSE 0
                    END
                ), 0) AS rejected_litres,

                COALESCE(SUM(
                    CASE
                        WHEN d.status = 'Accepted'
                        THEN d.amount ELSE 0
                    END
                ), 0) AS total_amount

            FROM deliveries d
            JOIN farmers f
                ON d.farmer_id = f.farmer_id

            WHERE d.delivery_date BETWEEN %s AND %s
        """ + condition, tuple(params))

        report = cursor.fetchone()

        # Collection summary for the current secretary's dairies.
        if current_user.role == "secretary":

            dairy_condition = ""
            dairy_params = [selected_from_date, selected_to_date]

            if selected_shift:
                dairy_condition = " AND d.shift = %s"
                dairy_params.append(selected_shift)

            dairy_params.append(current_user.id)

            cursor.execute("""
                SELECT
                    da.dairy_id,
                    da.dairy_name,

                    COUNT(d.delivery_id) AS total_deliveries,

                    COALESCE(SUM(
                        CASE
                            WHEN d.status = 'Accepted'
                            THEN d.litres ELSE 0
                        END
                    ), 0) AS accepted_litres,

                    COALESCE(SUM(
                        CASE
                            WHEN d.status = 'Rejected'
                            THEN d.litres ELSE 0
                        END
                    ), 0) AS rejected_litres,

                    COALESCE(SUM(
                        CASE
                            WHEN d.status = 'Accepted'
                            THEN d.amount ELSE 0
                        END
                    ), 0) AS total_amount

                FROM dairies da

                LEFT JOIN farmers f
                    ON da.dairy_id = f.dairy_id

                LEFT JOIN deliveries d
                    ON f.farmer_id = d.farmer_id
                    AND d.delivery_date BETWEEN %s AND %s
            """ + dairy_condition + """

                WHERE da.created_by_user_id = %s

                GROUP BY da.dairy_id, da.dairy_name
                ORDER BY da.dairy_name
            """, tuple(dairy_params))

            dairy_summaries = cursor.fetchall()

        # Individual delivery records
        detail_condition = ""
        detail_params = [selected_from_date, selected_to_date]

        if dairy_id is not None:
            detail_condition = " AND f.dairy_id = %s"
            detail_params.append(dairy_id)
        elif current_user.role == "secretary":
            detail_condition = """
                AND f.dairy_id IN (
                    SELECT dairy_id
                    FROM dairies
                    WHERE created_by_user_id = %s
                )
            """
            detail_params.append(current_user.id)

        if selected_shift:
            detail_condition += " AND d.shift = %s"
            detail_params.append(selected_shift)

        cursor.execute("""
            SELECT
                d.delivery_id,
                f.name,
                d.shift,
                d.litres,
                d.fat,
                d.amount,
                d.status,
                da.dairy_name

            FROM deliveries d

            JOIN farmers f
                ON d.farmer_id = f.farmer_id

            LEFT JOIN dairies da
                ON f.dairy_id = da.dairy_id

            WHERE d.delivery_date BETWEEN %s AND %s
        """ + detail_condition + """
            ORDER BY da.dairy_name, f.name, d.shift
        """, tuple(detail_params))

        deliveries = cursor.fetchall()

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "daily_report.html",
        report=report,
        deliveries=deliveries,
        dairies=dairies,
        dairy_summaries=dairy_summaries,
        selected_dairy_id=selected_dairy_id,
        from_date=selected_from_date.isoformat(),
        to_date=selected_to_date.isoformat(),
        selected_shift=selected_shift
    )

@app.route("/secretary-payments")
@login_required
def secretary_payments():

    if current_user.role != "secretary":
        return "Access denied", 403

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("secretary_dashboard"))

    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT
                ps.statement_id,
                ps.farmer_id,
                f.dairy_farmer_no,
                f.name AS farmer_name,
                da.dairy_name,
                ps.period_start,
                ps.period_end,
                ps.total_litres,
                ps.total_amount,
                ps.advance_total,
                ps.net_payable,
                ps.status,

                COALESCE(p.amount_paid, 0) AS amount_paid,
                p.payment_id,
                p.latest_payment_date,
                p.payment_methods

            FROM payment_statements ps

            JOIN farmers f
                ON ps.farmer_id = f.farmer_id

            JOIN dairies da
                ON f.dairy_id = da.dairy_id

            LEFT JOIN (
                SELECT
                    statement_id,
                    MAX(payment_id) AS payment_id,
                    SUM(amount_paid) AS amount_paid,
                    MAX(payment_date) AS latest_payment_date,
                    GROUP_CONCAT(
                        DISTINCT payment_method
                        SEPARATOR ', '
                    ) AS payment_methods

                FROM payments
                GROUP BY statement_id
            ) p
                ON ps.statement_id = p.statement_id

            WHERE da.created_by_user_id = %s

            ORDER BY ps.statement_id DESC
        """, (current_user.id,))

        payment_records = cursor.fetchall()

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "secretary_payments.html",
        payment_records=payment_records
    )



@app.route("/generate-payment-statements", methods=["GET", "POST"])
@login_required
def generate_payment_statements():

    if current_user.role != "secretary":
        return "Access denied", 403

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.", "error")
        return redirect(url_for("secretary_dashboard"))

    cursor = connection.cursor(dictionary=True)

    try:

        if request.method == "POST":

            period_start = request.form.get("period_start")
            period_end = request.form.get("period_end")

            if not period_start or not period_end:
                flash("Please select both dates.", "error")
                return redirect(url_for("generate_payment_statements"))

            try:
                selected_start, selected_end = parse_payment_period(
                    period_start, period_end
                )
            except ValueError:
                flash("Please select valid payment period dates.", "error")
                return redirect(url_for("generate_payment_statements"))

            if selected_end >= date.today():
                flash(
                    "Select a completed payment period: 1–15 or 16–month-end.",
                    "error"
                )
                return redirect(url_for("generate_payment_statements"))

            connection.start_transaction()

            cursor.execute("""
                SELECT f.farmer_id, f.dairy_id
                FROM farmers f
                JOIN dairies da
                    ON f.dairy_id = da.dairy_id
                WHERE da.created_by_user_id = %s
                ORDER BY f.dairy_id, f.farmer_id
            """, (current_user.id,))

            farmers = cursor.fetchall()

            if not farmers:
                flash("No farmers found in your dairies.", "warning")
                return redirect(url_for("generate_payment_statements"))

            generated_count = 0
            closed_count = 0
            existing_count = 0
            overlap_count = 0
            no_delivery_count = 0

            for farmer in farmers:

                farmer_id = farmer["farmer_id"]

                cursor.execute("""
                    SELECT farmer_id
                    FROM farmers
                    WHERE farmer_id = %s
                    FOR UPDATE
                """, (farmer_id,))
                if cursor.fetchone() is None:
                    continue

                cursor.execute("""
                    SELECT 1
                    FROM payment_period_closures
                    WHERE dairy_id = %s
                      AND period_start = %s
                      AND period_end = %s
                    LIMIT 1
                """, (
                    farmer["dairy_id"],
                    selected_start,
                    selected_end
                ))
                if cursor.fetchone():
                    closed_count += 1
                    continue

                # Prevent exact duplicates and any other overlapping period.
                cursor.execute("""
                    SELECT statement_id, period_start, period_end
                    FROM payment_statements
                    WHERE farmer_id = %s
                      AND period_start <= %s
                      AND period_end >= %s
                    FOR UPDATE
                """, (farmer_id, selected_end, selected_start))
                overlapping_statements = [
                    statement
                    for statement in cursor.fetchall()
                    if periods_overlap(
                        statement["period_start"],
                        statement["period_end"],
                        selected_start,
                        selected_end
                    )
                ]

                if overlapping_statements:
                    exact_match = any(
                        statement["period_start"] == selected_start
                        and statement["period_end"] == selected_end
                        for statement in overlapping_statements
                    )
                    if exact_match:
                        existing_count += 1
                    else:
                        overlap_count += 1
                    continue

                # Calculate accepted milk deliveries
                cursor.execute("""
                    SELECT
                        COALESCE(SUM(litres), 0) AS total_litres,
                        COALESCE(SUM(amount), 0) AS total_amount
                    FROM deliveries
                    WHERE farmer_id = %s
                    AND delivery_date BETWEEN %s AND %s
                    AND status = 'Accepted'
                """, (farmer_id, selected_start, selected_end))

                milk = cursor.fetchone()

                total_litres = milk["total_litres"]
                total_amount = milk["total_amount"]

                # Skip farmers without accepted deliveries
                if total_litres == 0:
                    no_delivery_count += 1
                    continue

                # Get advances not already linked to a statement
                cursor.execute("""
                    SELECT
                        a.advance_id,
                        a.amount
                    FROM advances a
                    LEFT JOIN statement_advances sa
                        ON a.advance_id = sa.advance_id
                    WHERE a.farmer_id = %s
                    AND a.advance_date BETWEEN %s AND %s
                    AND sa.advance_id IS NULL
                """, (farmer_id, selected_start, selected_end))

                advances = cursor.fetchall()

                advance_total = sum(
                    (advance["amount"] for advance in advances),
                    Decimal("0")
                )

                # Calculate net payable
                net_payable = max(
                    total_amount - advance_total,
                    Decimal("0")
                )

                # Create individual Draft statement
                cursor.execute("""
                    INSERT INTO payment_statements (
                        farmer_id,
                        period_start,
                        period_end,
                        total_litres,
                        total_amount,
                        advance_total,
                        net_payable,
                        status,
                        generated_by
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, 'Draft', %s)
                """, (
                    farmer_id,
                    selected_start,
                    selected_end,
                    total_litres,
                    total_amount,
                    advance_total,
                    net_payable,
                    current_user.id
                ))

                statement_id = cursor.lastrowid

                # Link advances to this statement
                for advance in advances:
                    cursor.execute("""
                        INSERT INTO statement_advances (
                            statement_id,
                            advance_id
                        )
                        VALUES (%s, %s)
                    """, (
                        statement_id,
                        advance["advance_id"]
                    ))

                generated_count += 1

            connection.commit()

            skip_summary = (
                f"{existing_count} already had a statement, "
                f"{overlap_count} had an overlapping statement period, "
                f"{no_delivery_count} had no accepted deliveries, and "
                f"{closed_count} belonged to a finalized period."
            )
            if generated_count:
                flash(
                    f"{generated_count} payment statements generated. "
                    f"Skipped: {skip_summary}",
                    "success"
                )
            else:
                flash(
                    f"No payment statements were generated. {skip_summary}",
                    "warning"
                )

            return redirect(url_for("generate_payment_statements"))

        default_period_start, default_period_end = latest_completed_period(
            date.today()
        )
        return render_template(
            "generate_payment_statements.html",
            default_period_start=default_period_start.isoformat(),
            default_period_end=default_period_end.isoformat(),
            today_date=date.today().isoformat()
        )

    except Exception as error:
        connection.rollback()
        print("Generate Statements Error:", error)
        flash("Unable to generate payment statements.", "error")
        return redirect(url_for("secretary_dashboard"))

    finally:
        cursor.close()
        connection.close()

# --------------------------------------------------
# SECRETARY - RECORD FARMER PAYMENT
# --------------------------------------------------

PAYMENT_METHOD_OPTIONS = ("Cash", "Bank Transfer", "UPI", "Cheque")


def _get_payment_statement_balances(
    cursor,
    secretary_id,
    dairy_id=None,
    lock_statements=False
):
    conditions = [
        "ps.status IN ('Finalized', 'Paid')",
        "da.created_by_user_id = %s"
    ]
    params = [secretary_id]
    if dairy_id is not None:
        conditions.append("da.dairy_id = %s")
        params.append(dairy_id)

    cursor.execute("""
        SELECT
            ps.statement_id,
            ps.farmer_id,
            ps.period_start,
            ps.period_end,
            ps.net_payable,
            ps.status,
            f.name AS farmer_name,
            f.dairy_farmer_no,
            da.dairy_id,
            da.dairy_name
        FROM payment_statements ps
        JOIN farmers f ON ps.farmer_id = f.farmer_id
        JOIN dairies da ON f.dairy_id = da.dairy_id
        WHERE """ + " AND ".join(conditions) + """
        ORDER BY da.dairy_name, f.name, ps.period_start DESC
    """ + (" FOR UPDATE" if lock_statements else ""), tuple(params))
    statements = cursor.fetchall()
    statement_ids = [item["statement_id"] for item in statements]
    if not statement_ids:
        return statements

    placeholders = ",".join(["%s"] * len(statement_ids))
    cursor.execute(f"""
        SELECT
            statement_id,
            MAX(payment_id) AS payment_id,
            COALESCE(SUM(amount_paid), 0) AS total_paid
        FROM payments
        WHERE statement_id IN ({placeholders})
        GROUP BY statement_id
    """, tuple(statement_ids))
    payment_rows = cursor.fetchall()
    total_paid_by_statement = {
        row["statement_id"]: Decimal(str(row["total_paid"]))
        for row in payment_rows
    }
    payment_id_by_statement = {
        row["statement_id"]: row["payment_id"]
        for row in payment_rows
    }

    cursor.execute(f"""
        SELECT statement_id, COALESCE(SUM(amount_allocated), 0) AS pending_operator_amount
        FROM operator_payment_transfer_allocations
        WHERE distributed_at IS NULL
          AND statement_id IN ({placeholders})
        GROUP BY statement_id
    """, tuple(statement_ids))
    pending_operator_by_statement = {
        row["statement_id"]: Decimal(str(row["pending_operator_amount"]))
        for row in cursor.fetchall()
    }

    for statement in statements:
        statement["payment_id"] = payment_id_by_statement.get(
            statement["statement_id"]
        )
        statement["total_paid"] = total_paid_by_statement.get(
            statement["statement_id"],
            Decimal("0")
        )
        statement["pending_operator_amount"] = pending_operator_by_statement.get(
            statement["statement_id"],
            Decimal("0")
        )
        statement["remaining"] = max(
            Decimal(str(statement["net_payable"]))
            - statement["total_paid"]
            - statement["pending_operator_amount"],
            Decimal("0")
        )

    return statements


@app.route("/record-farmer-payment", methods=["GET", "POST"])
@login_required
def record_farmer_payment():

    if current_user.role != "secretary":
        return "Access denied", 403

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.")
        return redirect(url_for("secretary_dashboard"))

    cursor = connection.cursor(dictionary=True)

    selected_dairy_id = request.args.get("dairy_id", type=int)
    try:
        if request.method == "POST":
            selected_dairy_id = request.form.get("dairy_id", type=int)
            payment_scope = request.form.get("payment_scope", "")
            payment_method = request.form.get("payment_method", "")
            if not selected_dairy_id:
                flash("Select a dairy before recording a payment.", "error")
                return redirect(url_for("record_farmer_payment"))
            if payment_method not in PAYMENT_METHOD_OPTIONS:
                flash("Select a valid payment method.", "error")
                return redirect(url_for(
                    "record_farmer_payment",
                    dairy_id=selected_dairy_id
                ))

            connection.start_transaction()
            cursor.execute("""
                SELECT dairy_id
                FROM dairies
                WHERE dairy_id = %s
                  AND created_by_user_id = %s
                FOR UPDATE
            """, (selected_dairy_id, current_user.id))
            if not cursor.fetchone():
                connection.rollback()
                flash("Selected dairy was not found.", "error")
                return redirect(url_for("record_farmer_payment"))

            if payment_scope == "operator_transfer":
                statements = _get_payment_statement_balances(
                    cursor,
                    current_user.id,
                    dairy_id=selected_dairy_id,
                    lock_statements=True
                )
                payable_statements = [
                    statement for statement in statements
                    if statement["status"] == "Finalized"
                    and statement["remaining"] > 0
                ]
                transfer_total = sum(
                    (statement["remaining"] for statement in payable_statements),
                    Decimal("0")
                )
                if transfer_total <= 0:
                    connection.rollback()
                    flash("This dairy has no unpaid finalized statements to transfer.", "warning")
                    return redirect(url_for(
                        "record_farmer_payment",
                        dairy_id=selected_dairy_id
                    ))

                cursor.execute("""
                    SELECT user_id
                    FROM operators
                    WHERE dairy_id = %s
                    FOR UPDATE
                """, (selected_dairy_id,))
                operator = cursor.fetchone()
                if not operator:
                    connection.rollback()
                    flash("No operator is assigned to this dairy.", "error")
                    return redirect(url_for(
                        "record_farmer_payment",
                        dairy_id=selected_dairy_id
                    ))

                cursor.execute("""
                    INSERT INTO operator_payment_transfers
                    (dairy_id, operator_user_id, total_amount, payment_date,
                     payment_method, recorded_by)
                    VALUES (%s, %s, %s, %s, %s, %s)
                """, (
                    selected_dairy_id,
                    operator["user_id"],
                    transfer_total,
                    date.today(),
                    payment_method,
                    current_user.id
                ))
                transfer_id = cursor.lastrowid
                for statement in payable_statements:
                    cursor.execute("""
                        INSERT INTO operator_payment_transfer_allocations
                        (transfer_id, statement_id, amount_allocated)
                        VALUES (%s, %s, %s)
                    """, (
                        transfer_id,
                        statement["statement_id"],
                        statement["remaining"]
                    ))

                connection.commit()
                flash(
                    f"₹{transfer_total:.2f} transfer recorded for "
                    f"{len(payable_statements)} farmer statement(s). "
                    "The operator must confirm each farmer distribution.",
                    "success"
                )
                return redirect(url_for(
                    "record_farmer_payment",
                    dairy_id=selected_dairy_id
                ))

            if payment_scope != "farmer":
                connection.rollback()
                flash("Select a payment target.", "error")
                return redirect(url_for(
                    "record_farmer_payment",
                    dairy_id=selected_dairy_id
                ))

            statement_id = request.form.get("statement_id", type=int)
            try:
                amount_paid = Decimal(request.form.get("amount_paid", ""))
            except (InvalidOperation, TypeError):
                connection.rollback()
                flash("Enter a valid payment amount.", "error")
                return redirect(url_for(
                    "record_farmer_payment",
                    dairy_id=selected_dairy_id
                ))

            if not amount_paid.is_finite() or amount_paid <= 0:
                connection.rollback()
                flash("Payment amount must be greater than zero.", "error")
                return redirect(url_for(
                    "record_farmer_payment",
                    dairy_id=selected_dairy_id
                ))
            if not statement_id:
                connection.rollback()
                flash("Select a farmer statement.", "error")
                return redirect(url_for(
                    "record_farmer_payment",
                    dairy_id=selected_dairy_id
                ))

            cursor.execute("""
                SELECT ps.statement_id, ps.net_payable, ps.status
                FROM payment_statements ps
                JOIN farmers f ON ps.farmer_id = f.farmer_id
                JOIN dairies da ON f.dairy_id = da.dairy_id
                WHERE ps.statement_id = %s
                  AND f.dairy_id = %s
                  AND da.created_by_user_id = %s
                FOR UPDATE
            """, (statement_id, selected_dairy_id, current_user.id))
            statement = cursor.fetchone()
            if not statement or statement["status"] != "Finalized":
                connection.rollback()
                flash("Only unpaid finalized statements can receive payments.", "error")
                return redirect(url_for(
                    "record_farmer_payment",
                    dairy_id=selected_dairy_id
                ))

            cursor.execute("""
                SELECT COALESCE(SUM(amount_paid), 0) AS total_paid
                FROM payments
                WHERE statement_id = %s
            """, (statement_id,))
            total_paid = Decimal(str(cursor.fetchone()["total_paid"]))
            cursor.execute("""
                SELECT COALESCE(SUM(amount_allocated), 0) AS pending_operator_amount
                FROM operator_payment_transfer_allocations
                WHERE statement_id = %s
                  AND distributed_at IS NULL
            """, (statement_id,))
            pending_operator_amount = Decimal(
                str(cursor.fetchone()["pending_operator_amount"])
            )
            net_payable = Decimal(str(statement["net_payable"]))
            remaining = max(
                net_payable - total_paid - pending_operator_amount,
                Decimal("0")
            )
            if amount_paid > remaining:
                connection.rollback()
                flash("Payment cannot exceed the available statement balance.", "error")
                return redirect(url_for(
                    "record_farmer_payment",
                    dairy_id=selected_dairy_id
                ))

            cursor.execute("""
                INSERT INTO payments
                (statement_id, amount_paid, payment_date,
                 payment_method, recorded_by)
                VALUES (%s, %s, %s, %s, %s)
            """, (
                statement_id,
                amount_paid,
                date.today(),
                payment_method,
                current_user.id
            ))
            if total_paid + amount_paid >= net_payable:
                cursor.execute("""
                    UPDATE payment_statements
                    SET status = 'Paid'
                    WHERE statement_id = %s
                """, (statement_id,))

            connection.commit()
            flash("Farmer payment recorded successfully!", "success")
            return redirect(url_for(
                "record_farmer_payment",
                dairy_id=selected_dairy_id
            ))

        cursor.execute("""
            SELECT
                d.dairy_id,
                d.dairy_name,
                d.dairy_code,
                o.user_id AS operator_user_id,
                COALESCE(o.operator_name, u.username) AS operator_name
            FROM dairies d
            LEFT JOIN operators o ON o.dairy_id = d.dairy_id
            LEFT JOIN users u ON u.user_id = o.user_id
            WHERE d.created_by_user_id = %s
            ORDER BY d.dairy_name
        """, (current_user.id,))
        dairies = cursor.fetchall()
        selected_dairy = next(
            (dairy for dairy in dairies
             if dairy["dairy_id"] == selected_dairy_id),
            None
        )
        if selected_dairy_id and selected_dairy is None:
            flash("Selected dairy was not found.", "error")
            selected_dairy_id = None

        statements = _get_payment_statement_balances(
            cursor,
            current_user.id,
            dairy_id=selected_dairy_id
        )
        operator_transfer_total = sum(
            (
                statement["remaining"]
                for statement in statements
                if statement["status"] == "Finalized"
            ),
            Decimal("0")
        )

        transfer_conditions = ["d.created_by_user_id = %s"]
        transfer_params = [current_user.id]
        if selected_dairy_id:
            transfer_conditions.append("t.dairy_id = %s")
            transfer_params.append(selected_dairy_id)
        cursor.execute("""
            SELECT
                t.transfer_id,
                t.total_amount,
                t.payment_date,
                t.payment_method,
                t.status,
                d.dairy_name,
                o.operator_name,
                (SELECT COUNT(*)
                 FROM operator_payment_transfer_allocations a
                 WHERE a.transfer_id = t.transfer_id
                   AND a.distributed_at IS NULL) AS pending_distributions
            FROM operator_payment_transfers t
            JOIN dairies d ON t.dairy_id = d.dairy_id
            JOIN operators o ON t.operator_user_id = o.user_id
            WHERE """ + " AND ".join(transfer_conditions) + """
            ORDER BY t.created_at DESC, t.transfer_id DESC
        """, tuple(transfer_params))
        operator_transfers = cursor.fetchall()

    except Exception:
        connection.rollback()
        raise

    finally:
        cursor.close()
        connection.close()

    return render_template(
        "record_farmer_payment.html",
        dairies=dairies,
        selected_dairy=selected_dairy,
        selected_dairy_id=selected_dairy_id,
        statements=statements,
        operator_transfer_total=operator_transfer_total,
        operator_transfers=operator_transfers,
        payment_methods=PAYMENT_METHOD_OPTIONS
    )


@app.route("/record-farmer-payment/farmer", methods=["GET"])
@login_required
def select_farmer_payment():
    if current_user.role != "secretary":
        return "Access denied", 403

    dairy_id = request.args.get("dairy_id", type=int)
    if not dairy_id:
        flash("Select a dairy before choosing a farmer.", "error")
        return redirect(url_for("record_farmer_payment"))

    connection = get_connection()
    if connection is None:
        flash("Database connection failed.", "error")
        return redirect(url_for(
            "record_farmer_payment",
            dairy_id=dairy_id
        ))

    cursor = connection.cursor(dictionary=True)
    try:
        cursor.execute("""
            SELECT dairy_id, dairy_name, dairy_code
            FROM dairies
            WHERE dairy_id = %s
              AND created_by_user_id = %s
        """, (dairy_id, current_user.id))
        dairy = cursor.fetchone()
        if not dairy:
            flash("Selected dairy was not found.", "error")
            return redirect(url_for("record_farmer_payment"))

        statements = _get_payment_statement_balances(
            cursor,
            current_user.id,
            dairy_id=dairy_id
        )
        farmer_map = {}
        for statement in statements:
            if statement["status"] != "Finalized" or statement["remaining"] <= 0:
                continue

            farmer_id = statement["farmer_id"]
            farmer = farmer_map.setdefault(farmer_id, {
                "farmer_id": farmer_id,
                "farmer_name": statement["farmer_name"],
                "dairy_farmer_no": statement["dairy_farmer_no"],
                "remaining": Decimal("0")
            })
            farmer["remaining"] += statement["remaining"]

        farmers = list(farmer_map.values())
        return render_template(
            "select_farmer_payment.html",
            dairy=dairy,
            farmers=farmers,
            statements=statements,
            payment_methods=PAYMENT_METHOD_OPTIONS
        )
    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()


@app.route("/operator-payment-distributions", methods=["GET", "POST"])
@login_required
def operator_payment_distributions():
    if current_user.role != "operator":
        return "Access denied", 403

    connection = get_connection()
    if connection is None:
        flash("Database connection failed.", "error")
        return redirect(url_for("operator_dashboard"))

    cursor = connection.cursor(dictionary=True)
    try:
        if request.method == "POST":
            transfer_id = request.form.get("transfer_id", type=int)
            farmer_id = request.form.get("farmer_id", type=int)
            distribution_method = request.form.get("distribution_method", "")
            if (
                not transfer_id
                or not farmer_id
                or distribution_method not in PAYMENT_METHOD_OPTIONS
            ):
                flash("Select a valid farmer distribution and payment method.", "error")
                return redirect(url_for("operator_payment_distributions"))

            connection.start_transaction()
            cursor.execute("""
                SELECT transfer_id, dairy_id, status
                FROM operator_payment_transfers
                WHERE transfer_id = %s
                  AND operator_user_id = %s
                FOR UPDATE
            """, (transfer_id, current_user.id))
            transfer = cursor.fetchone()
            if not transfer or transfer["status"] == "Distributed":
                connection.rollback()
                flash("This operator transfer is not available for distribution.", "error")
                return redirect(url_for("operator_payment_distributions"))

            cursor.execute("""
                SELECT
                    a.statement_id,
                    a.amount_allocated,
                    ps.net_payable,
                    ps.status
                FROM operator_payment_transfer_allocations a
                JOIN payment_statements ps ON ps.statement_id = a.statement_id
                JOIN farmers f ON f.farmer_id = ps.farmer_id
                WHERE a.transfer_id = %s
                  AND f.farmer_id = %s
                  AND f.dairy_id = %s
                  AND a.distributed_at IS NULL
                FOR UPDATE
            """, (transfer_id, farmer_id, transfer["dairy_id"]))
            allocations = cursor.fetchall()
            if not allocations:
                connection.rollback()
                flash("This farmer distribution was already confirmed.", "error")
                return redirect(url_for("operator_payment_distributions"))

            if any(item["status"] != "Finalized" for item in allocations):
                connection.rollback()
                flash("One or more farmer statements are no longer payable.", "error")
                return redirect(url_for("operator_payment_distributions"))

            statement_ids = [item["statement_id"] for item in allocations]
            placeholders = ",".join(["%s"] * len(statement_ids))
            cursor.execute(f"""
                SELECT statement_id, COALESCE(SUM(amount_paid), 0) AS total_paid
                FROM payments
                WHERE statement_id IN ({placeholders})
                GROUP BY statement_id
            """, tuple(statement_ids))
            total_paid_by_statement = {
                row["statement_id"]: Decimal(str(row["total_paid"]))
                for row in cursor.fetchall()
            }

            for allocation in allocations:
                statement_id = allocation["statement_id"]
                total_paid = total_paid_by_statement.get(
                    statement_id,
                    Decimal("0")
                )
                amount_distributed = Decimal(str(allocation["amount_allocated"]))
                net_payable = Decimal(str(allocation["net_payable"]))
                if total_paid + amount_distributed > net_payable:
                    connection.rollback()
                    flash("An allocated amount exceeds its statement balance.", "error")
                    return redirect(url_for("operator_payment_distributions"))

                cursor.execute("""
                    INSERT INTO payments
                    (statement_id, amount_paid, payment_date,
                     payment_method, recorded_by)
                    VALUES (%s, %s, %s, %s, %s)
                """, (
                    statement_id,
                    amount_distributed,
                    date.today(),
                    distribution_method,
                    current_user.id
                ))
                if total_paid + amount_distributed >= net_payable:
                    cursor.execute("""
                        UPDATE payment_statements
                        SET status = 'Paid'
                        WHERE statement_id = %s
                    """, (statement_id,))

            cursor.execute(f"""
                UPDATE operator_payment_transfer_allocations
                SET distributed_at = CURRENT_TIMESTAMP,
                    distributed_by = %s,
                    distribution_method = %s
                WHERE transfer_id = %s
                  AND statement_id IN ({placeholders})
                  AND distributed_at IS NULL
            """, tuple([
                current_user.id,
                distribution_method,
                transfer_id
            ] + statement_ids))
            if cursor.rowcount != len(statement_ids):
                connection.rollback()
                flash("Unable to confirm all of this farmer's statements.", "error")
                return redirect(url_for("operator_payment_distributions"))

            cursor.execute("""
                SELECT
                    SUM(distributed_at IS NULL) AS pending_count,
                    COUNT(*) AS allocation_count
                FROM operator_payment_transfer_allocations
                WHERE transfer_id = %s
            """, (transfer_id,))
            distribution_counts = cursor.fetchone()
            if distribution_counts["pending_count"] == 0:
                transfer_status = "Distributed"
            elif distribution_counts["pending_count"] < distribution_counts["allocation_count"]:
                transfer_status = "Partially Distributed"
            else:
                transfer_status = "Pending"
            cursor.execute("""
                UPDATE operator_payment_transfers
                SET status = %s
                WHERE transfer_id = %s
            """, (transfer_status, transfer_id))
            connection.commit()
            flash("Farmer distribution confirmed.", "success")
            return redirect(url_for("operator_payment_distributions"))

        cursor.execute("""
            SELECT
                t.transfer_id,
                t.total_amount,
                t.payment_date AS transfer_date,
                t.payment_method AS transfer_method,
                t.status AS transfer_status,
                d.dairy_name,
                a.statement_id,
                a.amount_allocated,
                a.distributed_at,
                a.distribution_method,
                ps.period_start,
                ps.period_end,
                f.farmer_id,
                f.dairy_farmer_no,
                f.name AS farmer_name
            FROM operator_payment_transfers t
            JOIN dairies d ON t.dairy_id = d.dairy_id
            JOIN operator_payment_transfer_allocations a
                ON a.transfer_id = t.transfer_id
            JOIN payment_statements ps ON ps.statement_id = a.statement_id
            JOIN farmers f ON f.farmer_id = ps.farmer_id
            WHERE t.operator_user_id = %s
            ORDER BY t.created_at DESC, f.name, ps.period_start
        """, (current_user.id,))
        allocation_rows = cursor.fetchall()
        grouped_distributions = {}
        for row in allocation_rows:
            key = (row["transfer_id"], row["farmer_id"])
            distribution = grouped_distributions.get(key)
            if distribution is None:
                distribution = {
                    **row,
                    "statement_ids": [],
                    "period_labels": [],
                    "amount_allocated": Decimal("0"),
                    "pending_amount": Decimal("0"),
                    "pending": False
                }
                grouped_distributions[key] = distribution
            distribution["statement_ids"].append(row["statement_id"])
            distribution["period_labels"].append(
                f"{row['period_start'].strftime('%d-%m-%Y')} – "
                f"{row['period_end'].strftime('%d-%m-%Y')}"
            )
            allocated_amount = Decimal(str(row["amount_allocated"]))
            distribution["amount_allocated"] += allocated_amount
            if row["distributed_at"] is None:
                distribution["pending"] = True
                distribution["pending_amount"] += allocated_amount
        distributions = list(grouped_distributions.values())

    except Exception:
        connection.rollback()
        raise
    finally:
        cursor.close()
        connection.close()

    return render_template(
        "operator_payment_distributions.html",
        distributions=distributions,
        payment_methods=PAYMENT_METHOD_OPTIONS
    )


# --------------------------------------------------
# REVIEW AND FINALIZE PAYMENT STATEMENTS
# --------------------------------------------------



@app.route("/review-payment-statements", methods=["GET", "POST"])
@login_required
def review_payment_statements():

    if current_user.role != "secretary":
        return "Access denied", 403

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.", "error")
        return redirect(url_for("secretary_dashboard"))

    cursor = connection.cursor(dictionary=True)

    selected_dairy_id = None

    try:

        # -----------------------------------------
        # POST: VIEW FARMERS
        # -----------------------------------------

        if request.method == "POST":

            action = request.form.get("action")

            if action == "view_farmers":

                dairy_id = request.form.get("dairy_id", type=int)

                if not dairy_id:
                    flash("Please select a dairy.", "error")
                    return redirect(url_for("review_payment_statements"))

                cursor.execute("""
                    SELECT dairy_id
                    FROM dairies
                    WHERE dairy_id = %s
                      AND created_by_user_id = %s
                """, (dairy_id, current_user.id))

                if not cursor.fetchone():
                    flash("Selected dairy was not found.", "error")
                    return redirect(url_for("review_payment_statements"))

                return redirect(url_for(
                    "review_payment_statements",
                    dairy_id=dairy_id
                ))

            # -----------------------------------------
            # POST: FINALIZE SELECTED STATEMENTS
            # -----------------------------------------

            if request.form.get("bulk_action") == "finalize_selected":

                dairy_id = request.form.get("dairy_id", type=int)
                selected_dairy_id = dairy_id

                raw_ids = request.form.getlist("statement_ids")

                try:
                    statement_ids = list(set(
                        int(value) for value in raw_ids
                    ))
                except (ValueError, TypeError):
                    flash("Invalid statement selection.", "error")
                    return redirect(url_for(
                        "review_payment_statements",
                        dairy_id=dairy_id
                    ))

                if not dairy_id or not statement_ids:
                    flash("Please select at least one statement.", "error")
                    return redirect(url_for(
                        "review_payment_statements",
                        dairy_id=dairy_id
                    ))

                placeholders = ",".join(
                    ["%s"] * len(statement_ids)
                )

                # Lock and validate selected statements
                cursor.execute(f"""
                    SELECT
                        ps.statement_id,
                        ps.status,
                        ps.farmer_id,
                        ps.period_end,
                        f.dairy_id

                    FROM payment_statements ps

                    JOIN farmers f
                        ON ps.farmer_id = f.farmer_id

                    JOIN dairies da
                        ON f.dairy_id = da.dairy_id

                    WHERE ps.statement_id IN ({placeholders})
                    AND f.dairy_id = %s
                    AND da.created_by_user_id = %s

                    FOR UPDATE
                """, tuple(statement_ids + [dairy_id, current_user.id]))

                selected = cursor.fetchall()

                if len(selected) != len(statement_ids):
                    connection.rollback()

                    flash(
                        "Some statements do not belong to this dairy.",
                        "error"
                    )

                    return redirect(url_for(
                        "review_payment_statements",
                        dairy_id=dairy_id
                    ))

                # All selected statements must still be Draft
                if any(item["status"] != "Draft" for item in selected):
                    connection.rollback()

                    flash(
                        "Some statements are no longer Draft. Please refresh.",
                        "error"
                    )

                    return redirect(url_for(
                        "review_payment_statements",
                        dairy_id=dairy_id
                    ))

                today = date.today()
                if any(
                    not period_is_complete(item["period_end"], today)
                    for item in selected
                ):
                    connection.rollback()
                    flash(
                        "Statements can be finalized only after the period ends "
                        "(after the 15th or after month-end).",
                        "error"
                    )
                    return redirect(url_for(
                        "review_payment_statements",
                        dairy_id=dairy_id
                    ))

                # Do not finalize statements that already have payments
                cursor.execute(f"""
                    SELECT statement_id
                    FROM payments
                    WHERE statement_id IN ({placeholders})
                """, tuple(statement_ids))

                existing_payments = cursor.fetchall()

                if existing_payments:
                    connection.rollback()

                    flash(
                        "Some selected statements already have payment records.",
                        "error"
                    )

                    return redirect(url_for(
                        "review_payment_statements",
                        dairy_id=dairy_id
                    ))

                # Finalize all selected statements together
                cursor.execute(f"""
                    UPDATE payment_statements
                    SET status = 'Finalized',
                        finalized_at = CURRENT_TIMESTAMP,
                        finalized_by = %s
                    WHERE statement_id IN ({placeholders})
                    AND status = 'Draft'
                """, tuple([current_user.id] + statement_ids))

                if cursor.rowcount != len(statement_ids):
                    connection.rollback()

                    flash(
                        "Unable to finalize all selected statements.",
                        "error"
                    )

                    return redirect(url_for(
                        "review_payment_statements",
                        dairy_id=dairy_id
                    ))

                close_finalized_periods(
                    cursor, statement_ids, dairy_id, current_user.id
                )
                connection.commit()

                flash(
                    f"Successfully finalized {len(statement_ids)} payment statement(s)!",
                    "success"
                )

                return redirect(url_for(
                    "review_payment_statements",
                    dairy_id=dairy_id
                ))

            flash("Invalid request.", "error")

            return redirect(url_for("review_payment_statements"))

        # -----------------------------------------
        # GET: LOAD DAIRIES
        # -----------------------------------------

        cursor.execute("""
            SELECT
                dairy_id,
                dairy_name,
                dairy_code
            FROM dairies
            WHERE created_by_user_id = %s
            ORDER BY dairy_name
        """, (current_user.id,))

        dairies = cursor.fetchall()

        selected_dairy_id = request.args.get(
            "dairy_id",
            type=int
        )

        selected_dairy = None
        draft_statements = []

        # -----------------------------------------
        # LOAD DRAFT STATEMENTS FOR SELECTED DAIRY
        # -----------------------------------------

        if selected_dairy_id:

            cursor.execute("""
                SELECT
                    dairy_id,
                    dairy_name,
                    dairy_code
                FROM dairies
                WHERE dairy_id = %s
                  AND created_by_user_id = %s
            """, (selected_dairy_id, current_user.id))

            selected_dairy = cursor.fetchone()

            if not selected_dairy:
                flash("Selected dairy was not found.", "error")

                return redirect(url_for(
                    "review_payment_statements"
                ))

            cursor.execute("""
                SELECT
                    ps.statement_id,
                    ps.farmer_id,
                    f.name AS farmer_name,
                    f.village,
                    ps.period_start,
                    ps.period_end,
                    ps.total_litres,
                    ps.total_amount,
                    ps.advance_total,
                    ps.net_payable,
                    ps.status

                FROM payment_statements ps

                JOIN farmers f
                    ON ps.farmer_id = f.farmer_id

                JOIN dairies da
                    ON f.dairy_id = da.dairy_id

                WHERE ps.status = 'Draft'
                AND f.dairy_id = %s
                AND da.created_by_user_id = %s

                ORDER BY f.name, ps.statement_id DESC
            """, (selected_dairy_id, current_user.id))

            draft_statements = cursor.fetchall()
            for statement in draft_statements:
                statement["can_finalize"] = period_is_complete(
                    statement["period_end"], date.today()
                )

        return render_template(
            "review_payment_statements.html",
            dairies=dairies,
            selected_dairy=selected_dairy,
            selected_dairy_id=selected_dairy_id,
            draft_statements=draft_statements
        )

    except Exception as error:

        connection.rollback()

        print("Review Statements Error:", error)

        flash(
            "Unable to process payment statements. Please try again.",
            "error"
        )

        return redirect(url_for(
            "review_payment_statements",
            dairy_id=selected_dairy_id
        ))

    finally:
        cursor.close()
        connection.close()



# STEP 3: Finalize statements after confirmation
@app.route("/finalize-selected-payment-statements", methods=["POST"])
@login_required
def finalize_selected_payment_statements():

    if current_user.role != "secretary":
        return "Access denied", 403

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.", "error")
        return redirect(url_for("secretary_dashboard"))

    cursor = connection.cursor(dictionary=True)

    dairy_id = request.form.get("dairy_id", type=int)
    raw_ids = request.form.getlist("statement_ids")

    try:

        try:
            statement_ids = list(set(
                int(value) for value in raw_ids
            ))
        except (ValueError, TypeError):
            statement_ids = []

        if not dairy_id or not statement_ids:
            flash("Invalid statement selection.", "error")
            return redirect(url_for("review_payment_statements"))

        placeholders = ",".join(
            ["%s"] * len(statement_ids)
        )

        # Lock selected statements and verify ownership/status
        cursor.execute(f"""
            SELECT
                ps.statement_id,
                ps.status,
                ps.period_end
            FROM payment_statements ps

            JOIN farmers f
                ON ps.farmer_id = f.farmer_id

            JOIN dairies da
                ON f.dairy_id = da.dairy_id

            WHERE ps.statement_id IN ({placeholders})
            AND f.dairy_id = %s
            AND da.created_by_user_id = %s

            FOR UPDATE
        """, tuple(statement_ids + [dairy_id, current_user.id]))

        statements = cursor.fetchall()

        if len(statements) != len(statement_ids):
            connection.rollback()
            flash("Some selected statements are invalid.", "error")
            return redirect(url_for(
                "review_payment_statements",
                dairy_id=dairy_id
            ))

        if any(item["status"] != "Draft" for item in statements):
            connection.rollback()
            flash(
                "Only Draft statements can be finalized.",
                "error"
            )
            return redirect(url_for(
                "review_payment_statements",
                dairy_id=dairy_id
            ))

        today = date.today()
        if any(
            not period_is_complete(item["period_end"], today)
            for item in statements
        ):
            connection.rollback()
            flash(
                "Statements can be finalized only after the period ends "
                "(after the 15th or after month-end).",
                "error"
            )
            return redirect(url_for(
                "review_payment_statements",
                dairy_id=dairy_id
            ))

        # Check whether any selected statement already has payments
        cursor.execute(f"""
            SELECT COUNT(*) AS payment_count
            FROM payments
            WHERE statement_id IN ({placeholders})
        """, tuple(statement_ids))

        payment_count = cursor.fetchone()["payment_count"]

        if payment_count > 0:
            connection.rollback()
            flash(
                "Some selected statements already have recorded payments.",
                "error"
            )
            return redirect(url_for(
                "review_payment_statements",
                dairy_id=dairy_id
            ))

        # Finalize all selected statements together
        cursor.execute(f"""
            UPDATE payment_statements
            SET status = 'Finalized',
                finalized_at = CURRENT_TIMESTAMP,
                finalized_by = %s
            WHERE statement_id IN ({placeholders})
            AND status = 'Draft'
        """, tuple([current_user.id] + statement_ids))

        if cursor.rowcount != len(statement_ids):
            connection.rollback()
            flash(
                "Not all statements could be finalized. Please try again.",
                "error"
            )
            return redirect(url_for(
                "review_payment_statements",
                dairy_id=dairy_id
            ))

        close_finalized_periods(
            cursor, statement_ids, dairy_id, current_user.id
        )
        connection.commit()

        flash(
            f"{len(statement_ids)} payment statements finalized successfully!",
            "success"
        )

        return redirect(url_for(
            "review_payment_statements",
            dairy_id=dairy_id
        ))

    except Exception as error:
        connection.rollback()
        print("Finalize Selected Statements Error:", error)
        flash("Unable to finalize selected statements.", "error")
        return redirect(url_for(
            "review_payment_statements",
            dairy_id=dairy_id
        ))

    finally:
        cursor.close()
        connection.close()


@app.route("/my-passbook")
@login_required
def farmer_passbook():

    if current_user.role != "farmer":
        return "Access denied", 403

    farmer_id = get_logged_in_farmer_id()

    if farmer_id is None:
        flash("Farmer profile not found.", "error")
        return redirect(url_for("farmer_dashboard"))

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.", "error")
        return redirect(url_for("farmer_dashboard"))

    cursor = connection.cursor(dictionary=True)

    try:
        # 1. Get all milk delivery records
        cursor.execute("""
            SELECT
                delivery_id,
                delivery_date,
                shift,
                litres,
                fat,
                rate_per_litre,
                amount,
                status
            FROM deliveries
            WHERE farmer_id = %s
            ORDER BY delivery_date DESC, delivery_id DESC
        """, (farmer_id,))

        deliveries = cursor.fetchall()

        # 2. Get all advance records
        cursor.execute("""
            SELECT
                advance_id,
                advance_date,
                amount
            FROM advances
            WHERE farmer_id = %s
            ORDER BY advance_date DESC, advance_id DESC
        """, (farmer_id,))

        advances = cursor.fetchall()

        # 3. Get payment statements and their payment details
        cursor.execute("""
            SELECT
                ps.statement_id,
                ps.period_start,
                ps.period_end,
                ps.total_litres,
                ps.total_amount,
                ps.advance_total,
                ps.net_payable,
                ps.status,
                p.payment_id,
                p.amount_paid,
                p.payment_date,
                p.payment_method
            FROM payment_statements ps
            LEFT JOIN payments p
                ON ps.statement_id = p.statement_id
            WHERE ps.farmer_id = %s
            ORDER BY ps.period_start DESC, ps.statement_id DESC
        """, (farmer_id,))

        statements = cursor.fetchall()

        # Calculate totals
        total_litres = sum(
            float(item["litres"]) for item in deliveries
            if item["status"] == "Accepted"
        )

        total_milk_amount = sum(
            float(item["amount"]) for item in deliveries
            if item["status"] == "Accepted"
        )

        total_advances = sum(
            float(item["amount"]) for item in advances
        )

        total_paid = sum(
            float(item["amount_paid"] or 0) for item in statements
        )

        return render_template(
            "farmer_passbook.html",
            deliveries=deliveries,
            advances=advances,
            statements=statements,
            total_litres=total_litres,
            total_milk_amount=total_milk_amount,
            total_advances=total_advances,
            total_paid=total_paid
        )

    finally:
        cursor.close()
        connection.close()


@app.route("/my-payment-history")
@login_required
def my_payment_history():

    if current_user.role != "farmer":
        return "Access denied", 403

    farmer_id = get_logged_in_farmer_id()

    if farmer_id is None:
        flash("Farmer profile not found.", "error")
        return redirect(url_for("farmer_dashboard"))

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.", "error")
        return redirect(url_for("farmer_dashboard"))

    cursor = connection.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT
                ps.statement_id,
                ps.period_start,
                ps.period_end,
                ps.total_litres,
                ps.total_amount,
                ps.advance_total,
                ps.net_payable,
                ps.status,
                p.payment_id,
                p.amount_paid,
                p.payment_date,
                p.payment_method
            FROM payment_statements ps
            LEFT JOIN payments p
                ON ps.statement_id = p.statement_id
            WHERE ps.farmer_id = %s
            ORDER BY ps.period_start DESC, ps.statement_id DESC
        """, (farmer_id,))

        payment_history = cursor.fetchall()

        return render_template(
            "my_payment_history.html",
            payment_history=payment_history
        )

    finally:
        cursor.close()
        connection.close()

@app.route("/secretary/payment-history")
@login_required
def secretary_payment_history():

    if current_user.role != "secretary":
        return "Access denied", 403

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.", "error")
        return redirect(url_for("secretary_dashboard"))

    cursor = connection.cursor(dictionary=True)

    try:

        cursor.execute("""
            SELECT
                dairy_id,
                dairy_name,
                dairy_code
            FROM dairies
            WHERE created_by_user_id = %s
            ORDER BY dairy_name
        """, (current_user.id,))

        dairies = cursor.fetchall()

        selected_dairy_id = request.args.get(
            "dairy_id",
            type=int
        )

        selected_farmer_id = request.args.get(
            "farmer_id",
            type=int
        )

        selected_dairy = None
        selected_farmer = None
        farmers = []
        payment_history = []

        # Load farmers under selected dairy
        if selected_dairy_id:

            cursor.execute("""
                SELECT
                    dairy_id,
                    dairy_name,
                    dairy_code
                FROM dairies
                WHERE dairy_id = %s
                  AND created_by_user_id = %s
            """, (selected_dairy_id, current_user.id))

            selected_dairy = cursor.fetchone()

            if not selected_dairy:
                flash("Selected dairy was not found.", "error")
                return redirect(
                    url_for("secretary_payment_history")
                )

            cursor.execute("""
                SELECT
                    farmer_id,
                    dairy_farmer_no,
                    name,
                    village,
                    phone
                FROM farmers
                WHERE dairy_id = %s
                ORDER BY name
            """, (selected_dairy_id,))

            farmers = cursor.fetchall()

        # Load selected farmer's payment history
        if selected_farmer_id:

            if not selected_dairy_id:
                flash("Please select a dairy first.", "error")
                return redirect(
                    url_for("secretary_payment_history")
                )

            cursor.execute("""
                SELECT
                    farmer_id,
                    dairy_farmer_no,
                    name,
                    village
                FROM farmers
                WHERE farmer_id = %s
                AND dairy_id = %s
            """, (selected_farmer_id, selected_dairy_id))

            selected_farmer = cursor.fetchone()

            if not selected_farmer:
                flash(
                    "Selected farmer does not belong to this dairy.",
                    "error"
                )
                return redirect(
                    url_for(
                        "secretary_payment_history",
                        dairy_id=selected_dairy_id
                    )
                )

            cursor.execute("""
                SELECT
                    ps.statement_id,
                    p.payment_id,
                    ps.period_start,
                    ps.period_end,
                    ps.total_litres,
                    ps.total_amount,
                    ps.advance_total,
                    ps.net_payable,
                    ps.status,
                    p.amount_paid,
                    p.payment_date,
                    p.payment_method

                FROM payment_statements ps

                LEFT JOIN payments p
                    ON ps.statement_id = p.statement_id

                WHERE ps.farmer_id = %s

                ORDER BY
                    ps.period_start DESC,
                    ps.statement_id DESC
            """, (selected_farmer_id,))

            payment_history = cursor.fetchall()

        return render_template(
            "secretary_payment_history.html",
            dairies=dairies,
            farmers=farmers,
            selected_dairy=selected_dairy,
            selected_dairy_id=selected_dairy_id,
            selected_farmer=selected_farmer,
            selected_farmer_id=selected_farmer_id,
            payment_history=payment_history
        )

    except Exception as error:
        print("Secretary Payment History Error:", error)
        flash("Unable to load payment history.", "error")
        return redirect(url_for("secretary_dashboard"))

    finally:
        cursor.close()
        connection.close()


@app.route("/all-payment-history")
@login_required
def all_payment_history():
    if current_user.role not in ("farmer", "secretary"):
        return "Access denied", 403

    connection = get_connection()
    if connection is None:
        flash("Database connection failed.", "error")
        return redirect(url_for(
            "farmer_dashboard" if current_user.role == "farmer"
            else "secretary_dashboard"
        ))

    cursor = connection.cursor(dictionary=True)
    try:
        month_filter = request.args.get(
            "month",
            date.today().strftime("%Y-%m")
        ).strip()
        period_filter = request.args.get("period", "").strip()
        status_filter = request.args.get("status", "").strip()
        dairy_filter = request.args.get("dairy_id", type=int)
        farmer_filter = request.args.get("farmer_id", type=int)

        clauses = []
        params = []
        if current_user.role == "farmer":
            farmer_id = get_logged_in_farmer_id()
            if farmer_id is None:
                flash("Farmer profile not found.", "error")
                return redirect(url_for("farmer_dashboard"))
            clauses.append("ps.farmer_id = %s")
            params.append(farmer_id)
            dairy_filter = None
            farmer_filter = None
            dairies = []
            farmers = []
        else:
            clauses.append("da.created_by_user_id = %s")
            params.append(current_user.id)

            cursor.execute("""
                SELECT dairy_id, dairy_name, dairy_code
                FROM dairies
                WHERE created_by_user_id = %s
                ORDER BY dairy_name
            """, (current_user.id,))
            dairies = cursor.fetchall()

            authorized_dairy_ids = [item["dairy_id"] for item in dairies]
            if dairy_filter and dairy_filter not in authorized_dairy_ids:
                return "Access denied", 403
            if dairy_filter:
                clauses.append("da.dairy_id = %s")
                params.append(dairy_filter)

            cursor.execute("""
                SELECT
                    f.farmer_id,
                    f.dairy_farmer_no,
                    f.name,
                    f.dairy_id,
                    da.dairy_name
                FROM farmers f
                JOIN dairies da ON da.dairy_id = f.dairy_id
                WHERE da.created_by_user_id = %s
                ORDER BY f.name
            """, (current_user.id,))
            farmers = cursor.fetchall()

            authorized_farmers = {
                item["farmer_id"]: item["dairy_id"]
                for item in farmers
            }
            if farmer_filter and farmer_filter not in authorized_farmers:
                return "Access denied", 403
            if (
                farmer_filter
                and dairy_filter
                and authorized_farmers[farmer_filter] != dairy_filter
            ):
                return "Access denied", 403
            if farmer_filter:
                clauses.append("ps.farmer_id = %s")
                params.append(farmer_filter)

        if month_filter:
            try:
                month_start = date.fromisoformat(month_filter + "-01")
            except ValueError:
                flash("Select a valid month.", "error")
                return redirect(url_for("all_payment_history"))
            month_end = date(
                month_start.year,
                month_start.month,
                calendar.monthrange(month_start.year, month_start.month)[1]
            )
            clauses.append("ps.period_start BETWEEN %s AND %s")
            params.extend([month_start, month_end])

        if period_filter not in ("", "first", "second"):
            flash("Select a valid payment period.", "error")
            return redirect(url_for("all_payment_history"))
        if period_filter == "first":
            clauses.append("DAY(ps.period_start) = 1")
        elif period_filter == "second":
            clauses.append("DAY(ps.period_start) = 16")

        if status_filter not in ("", "Draft", "Finalized", "Paid"):
            flash("Select a valid statement status.", "error")
            return redirect(url_for("all_payment_history"))
        if status_filter:
            clauses.append("ps.status = %s")
            params.append(status_filter)

        cursor.execute("""
            SELECT
                ps.statement_id,
                ps.farmer_id,
                f.dairy_farmer_no,
                f.name AS farmer_name,
                da.dairy_id,
                da.dairy_name,
                da.dairy_code,
                ps.period_start,
                ps.period_end,
                ps.total_litres,
                ps.total_amount,
                ps.advance_total,
                ps.net_payable,
                ps.status,
                ps.finalized_at,
                finalized_user.username AS finalized_by_name,
                (SELECT COALESCE(SUM(d.litres), 0)
                 FROM deliveries d
                 WHERE d.farmer_id = ps.farmer_id
                   AND d.delivery_date BETWEEN ps.period_start AND ps.period_end
                   AND d.status = 'Accepted'
                   AND LOWER(d.shift) = 'morning') AS morning_litres,
                (SELECT COALESCE(SUM(d.litres), 0)
                 FROM deliveries d
                 WHERE d.farmer_id = ps.farmer_id
                   AND d.delivery_date BETWEEN ps.period_start AND ps.period_end
                   AND d.status = 'Accepted'
                   AND LOWER(d.shift) = 'evening') AS evening_litres,
                p.amount_paid,
                p.payment_id,
                p.payment_date,
                p.payment_method,
                p.payment_recorded_by
            FROM payment_statements ps
            JOIN farmers f ON ps.farmer_id = f.farmer_id
            JOIN dairies da ON f.dairy_id = da.dairy_id
            LEFT JOIN users finalized_user ON ps.finalized_by = finalized_user.user_id
            LEFT JOIN (
                SELECT
                    p.statement_id,
                    MAX(p.payment_id) AS payment_id,
                    SUM(p.amount_paid) AS amount_paid,
                    MAX(p.payment_date) AS payment_date,
                    GROUP_CONCAT(DISTINCT p.payment_method SEPARATOR ', ')
                        AS payment_method,
                    GROUP_CONCAT(DISTINCT u.username SEPARATOR ', ')
                        AS payment_recorded_by
                FROM payments p
                LEFT JOIN users u ON p.recorded_by = u.user_id
                GROUP BY p.statement_id
            ) p ON ps.statement_id = p.statement_id
            WHERE """ + " AND ".join(clauses) + """
            ORDER BY ps.period_start, ps.statement_id
        """, tuple(params))
        records = cursor.fetchall()

        history_groups = []
        for record in records:
            month_label = record["period_start"].strftime("%B %Y")
            if not history_groups or history_groups[-1]["month"] != month_label:
                history_groups.append({"month": month_label, "records": []})
            history_groups[-1]["records"].append(record)

        return render_template(
            "payment_history_all.html",
            history_groups=history_groups,
            dairies=dairies,
            farmers=farmers,
            dairy_filter=dairy_filter,
            farmer_filter=farmer_filter,
            month_filter=month_filter,
            period_filter=period_filter,
            status_filter=status_filter
        )
    finally:
        cursor.close()
        connection.close()


@app.route("/payment-statement/<int:statement_id>")
@login_required
def payment_statement_detail(statement_id):
    if current_user.role not in ("farmer", "secretary"):
        return "Access denied", 403

    connection = get_connection()
    if connection is None:
        flash("Database connection failed.", "error")
        return redirect(url_for("all_payment_history"))

    cursor = connection.cursor(dictionary=True)
    try:
        access_clause = "da.created_by_user_id = %s"
        access_value = current_user.id
        if current_user.role == "farmer":
            farmer_id = get_logged_in_farmer_id()
            if farmer_id is None:
                return "Access denied", 403
            access_clause = "ps.farmer_id = %s"
            access_value = farmer_id

        cursor.execute("""
            SELECT
                ps.statement_id,
                ps.farmer_id,
                f.dairy_farmer_no,
                f.name AS farmer_name,
                da.dairy_id,
                da.dairy_name,
                ps.period_start,
                ps.period_end,
                ps.total_litres,
                ps.total_amount,
                ps.advance_total,
                ps.net_payable,
                ps.status,
                ps.finalized_at,
                finalized_user.username AS finalized_by_name,
                p.amount_paid,
                p.payment_id,
                p.payment_date,
                p.payment_method,
                p.payment_recorded_by
            FROM payment_statements ps
            JOIN farmers f ON ps.farmer_id = f.farmer_id
            JOIN dairies da ON f.dairy_id = da.dairy_id
            LEFT JOIN users finalized_user ON ps.finalized_by = finalized_user.user_id
            LEFT JOIN (
                SELECT
                    p.statement_id,
                    MAX(p.payment_id) AS payment_id,
                    SUM(p.amount_paid) AS amount_paid,
                    MAX(p.payment_date) AS payment_date,
                    GROUP_CONCAT(DISTINCT p.payment_method SEPARATOR ', ')
                        AS payment_method,
                    GROUP_CONCAT(DISTINCT u.username SEPARATOR ', ')
                        AS payment_recorded_by
                FROM payments p
                LEFT JOIN users u ON p.recorded_by = u.user_id
                GROUP BY p.statement_id
            ) p ON ps.statement_id = p.statement_id
            WHERE ps.statement_id = %s
              AND """ + access_clause, (statement_id, access_value))
        statement = cursor.fetchone()
        if not statement:
            return "Payment statement not found", 404

        cursor.execute("""
            SELECT
                COALESCE(SUM(CASE
                    WHEN status = 'Accepted' AND LOWER(shift) = 'morning'
                    THEN litres ELSE 0 END), 0) AS morning_litres,
                COALESCE(SUM(CASE
                    WHEN status = 'Accepted' AND LOWER(shift) = 'evening'
                    THEN litres ELSE 0 END), 0) AS evening_litres
            FROM deliveries
            WHERE farmer_id = %s
              AND delivery_date BETWEEN %s AND %s
        """, (
            statement["farmer_id"],
            statement["period_start"],
            statement["period_end"]
        ))
        delivery_summary = cursor.fetchone()

        cursor.execute("""
            SELECT delivery_date, shift, litres, fat, rate_per_litre, amount, status
            FROM deliveries
            WHERE farmer_id = %s
              AND delivery_date BETWEEN %s AND %s
            ORDER BY delivery_date, shift
        """, (
            statement["farmer_id"],
            statement["period_start"],
            statement["period_end"]
        ))
        deliveries = cursor.fetchall()

        cursor.execute("""
            SELECT a.advance_date, a.amount
            FROM statement_advances sa
            JOIN advances a ON a.advance_id = sa.advance_id
            WHERE sa.statement_id = %s
            ORDER BY a.advance_date
        """, (statement_id,))
        advances = cursor.fetchall()

        return render_template(
            "payment_statement_detail.html",
            statement=statement,
            delivery_summary=delivery_summary,
            deliveries=deliveries,
            advances=advances
        )
    finally:
        cursor.close()
        connection.close()


@app.route("/old-milk-records")
@login_required
def old_milk_records():
    if current_user.role not in ("farmer", "operator", "secretary"):
        return "Access denied", 403

    connection = get_connection()
    if connection is None:
        flash("Database connection failed.", "error")
        return redirect(url_for(
            "farmer_dashboard" if current_user.role == "farmer"
            else "operator_dashboard" if current_user.role == "operator"
            else "secretary_dashboard"
        ))

    cursor = connection.cursor(dictionary=True)
    try:
        clauses = []
        params = []
        dairies = []
        farmers = []
        dairy_filter = request.args.get("dairy_id", type=int)
        farmer_filter = request.args.get("farmer_id", type=int)

        if current_user.role == "farmer":
            farmer_id = get_logged_in_farmer_id()
            if farmer_id is None:
                return "Access denied", 403
            cursor.execute(
                "SELECT dairy_id FROM farmers WHERE farmer_id = %s",
                (farmer_id,)
            )
            farmer_row = cursor.fetchone()
            if not farmer_row:
                return "Access denied", 403
            dairy_id = farmer_row["dairy_id"]
            clauses.append("d.farmer_id = %s")
            params.append(farmer_id)
            dairy_filter = None
        elif current_user.role == "operator":
            cursor.execute(
                "SELECT dairy_id FROM operators WHERE user_id = %s",
                (current_user.id,)
            )
            operator = cursor.fetchone()
            if not operator or operator["dairy_id"] is None:
                return "Access denied", 403
            dairy_id = operator["dairy_id"]
            clauses.append("f.dairy_id = %s")
            params.append(dairy_id)
        else:
            cursor.execute("""
                SELECT dairy_id, dairy_name, dairy_code
                FROM dairies
                WHERE created_by_user_id = %s
                ORDER BY dairy_name
            """, (current_user.id,))
            dairies = cursor.fetchall()
            authorized_dairy_ids = [item["dairy_id"] for item in dairies]
            if dairy_filter and dairy_filter not in authorized_dairy_ids:
                return "Access denied", 403
            clauses.append("da.created_by_user_id = %s")
            params.append(current_user.id)
            if dairy_filter:
                clauses.append("f.dairy_id = %s")
                params.append(dairy_filter)
            dairy_id = dairy_filter

        if current_user.role != "farmer":
            farmer_clause = "f.dairy_id = %s" if dairy_id else (
                "da.created_by_user_id = %s" if current_user.role == "secretary"
                else "f.dairy_id = %s"
            )
            farmer_param = dairy_id if dairy_id else (
                current_user.id if current_user.role == "secretary"
                else dairy_id
            )
            cursor.execute(f"""
                SELECT
                    f.farmer_id,
                    f.dairy_farmer_no,
                    f.name,
                    da.dairy_name
                FROM farmers f
                JOIN dairies da ON da.dairy_id = f.dairy_id
                WHERE {farmer_clause}
                ORDER BY f.name
            """, (farmer_param,))
            farmers = cursor.fetchall()
            authorized_farmer_ids = [item["farmer_id"] for item in farmers]
            if farmer_filter and farmer_filter not in authorized_farmer_ids:
                return "Access denied", 403
            if farmer_filter:
                clauses.append("d.farmer_id = %s")
                params.append(farmer_filter)

        from_filter = request.args.get("from_date", "").strip()
        to_filter = request.args.get("to_date", "").strip()

        if dairy_id is not None:
            active_periods = [(
                dairy_id,
                get_active_payment_period(cursor, dairy_id)
            )]
        else:
            active_periods = [
                (
                    dairy["dairy_id"],
                    get_active_payment_period(cursor, dairy["dairy_id"])
                )
                for dairy in dairies
            ]

        for active_dairy_id, active_period_range in active_periods:
            clauses.append(
                "NOT (f.dairy_id = %s AND d.delivery_date BETWEEN %s AND %s)"
            )
            params.extend([
                active_dairy_id,
                active_period_range[0],
                active_period_range[1]
            ])

        try:
            parsed_from = date.fromisoformat(from_filter) if from_filter else None
            parsed_to = date.fromisoformat(to_filter) if to_filter else None
        except ValueError:
            flash("Enter valid date filters.", "error")
            return redirect(url_for("old_milk_records"))
        if parsed_from and parsed_to and parsed_from > parsed_to:
            flash("From date cannot be after the to date.", "error")
            return redirect(url_for("old_milk_records"))
        if parsed_from:
            clauses.append("d.delivery_date >= %s")
            params.append(parsed_from)
        if parsed_to:
            clauses.append("d.delivery_date <= %s")
            params.append(parsed_to)

        cursor.execute("""
            SELECT
                d.delivery_id,
                d.delivery_date,
                d.farmer_id,
                f.dairy_farmer_no,
                f.name AS farmer_name,
                da.dairy_name,
                d.shift,
                d.litres,
                d.fat,
                d.rate_per_litre,
                d.amount,
                d.status
            FROM deliveries d
            JOIN farmers f ON f.farmer_id = d.farmer_id
            JOIN dairies da ON da.dairy_id = f.dairy_id
            WHERE """ + " AND ".join(clauses) + """
            ORDER BY d.delivery_date, d.farmer_id, d.shift, d.delivery_id
        """, tuple(params))
        deliveries = cursor.fetchall()

        return render_template(
            "old_milk_records.html",
            deliveries=deliveries,
            dairies=dairies,
            farmers=farmers,
            dairy_filter=dairy_filter,
            farmer_filter=farmer_filter,
            from_filter=from_filter,
            to_filter=to_filter
        )
    finally:
        cursor.close()
        connection.close()


@app.route("/farmer-payment-history")
@login_required
def farmer_payment_history():

    if current_user.role != "secretary":
        return "Access denied", 403

    farmer_id = request.args.get("farmer_id", type=int)

    statement_search = request.args.get(
        "statement_search",
        request.args.get("statement_id", "")
    ).strip()

    payment_status = request.args.get(
        "payment_status",
        request.args.get("status", "")
    ).strip()

    connection = get_connection()
    cursor = connection.cursor(dictionary=True)

    try:

        # Convert database dates into Indian date format
        def format_date(value):
            return format_indian_date(value)
            if value is None:
                return ""

            if hasattr(value, "strftime"):
                return value.strftime("%d-%m-%Y")

            return date.fromisoformat(str(value)[:10]).strftime("%d-%m-%Y")

        
        # Get only active farmers for the selection dropdown
        cursor.execute("""
            SELECT
                f.farmer_id,
                f.dairy_farmer_no,
                f.name AS farmer_name,
                f.village,
                f.phone,
                da.dairy_name
            FROM farmers f
            JOIN users u ON f.user_id = u.user_id
            JOIN dairies da ON da.dairy_id = f.dairy_id
            WHERE u.is_active = 1
              AND u.role = 'farmer'
            ORDER BY f.name
        """)

        farmers = cursor.fetchall()


        statements = []
        transactions = []

        summary = {
            "total_net_payable": Decimal("0"),
            "total_paid": Decimal("0"),
            "total_advances": Decimal("0"),
            "outstanding": Decimal("0")
        }

        if farmer_id:

            # Get farmer payment statements
            cursor.execute("""
                SELECT
                    ps.statement_id,
                    ps.farmer_id,
                    f.dairy_farmer_no,
                    da.dairy_name,
                    f.name AS farmer_name,
                    ps.period_start,
                    ps.period_end,
                    ps.total_litres,
                    ps.total_amount,
                    ps.advance_total,
                    ps.net_payable,
                    ps.status,

                    COALESCE(p.amount_paid, 0) AS amount_paid,

                    GREATEST(
                        ps.net_payable - COALESCE(p.amount_paid, 0),
                        0
                    ) AS outstanding_amount

                FROM payment_statements ps

                JOIN farmers f
                    ON ps.farmer_id = f.farmer_id
                JOIN dairies da
                    ON da.dairy_id = f.dairy_id

                LEFT JOIN (
                    SELECT
                        statement_id,
                        SUM(amount_paid) AS amount_paid
                    FROM payments
                    GROUP BY statement_id
                ) p
                    ON ps.statement_id = p.statement_id

                WHERE ps.farmer_id = %s

                AND (%s = '' OR ps.statement_id = %s)

                AND (
                    %s = ''
                    OR
                    CASE
                        WHEN COALESCE(p.amount_paid, 0) >= ps.net_payable
                            THEN 'paid'
                        WHEN COALESCE(p.amount_paid, 0) > 0
                            THEN 'partial'
                        ELSE 'pending'
                    END = %s
                )

                ORDER BY ps.statement_id DESC

            """, (
                farmer_id,
                statement_search,
                statement_search if statement_search else None,
                payment_status,
                payment_status
            ))

            statements = cursor.fetchall()

            # Calculate payment summary
            summary["total_net_payable"] = sum(
                (
                    item["net_payable"] or Decimal("0")
                    for item in statements
                ),
                Decimal("0")
            )

            summary["total_paid"] = sum(
                (
                    item["amount_paid"] or Decimal("0")
                    for item in statements
                ),
                Decimal("0")
            )

            summary["total_advances"] = sum(
                (
                    item["advance_total"] or Decimal("0")
                    for item in statements
                ),
                Decimal("0")
            )

            summary["outstanding"] = sum(
                (
                    item["outstanding_amount"] or Decimal("0")
                    for item in statements
                ),
                Decimal("0")
            )

            # Format statement dates
            for item in statements:
                item["period_start"] = format_date(item["period_start"])
                item["period_end"] = format_date(item["period_end"])

            # Get individual payment transactions
            cursor.execute("""
                SELECT
                    p.payment_id,
                    p.statement_id,
                    p.amount_paid,
                    p.payment_date,
                    p.payment_method,
                    p.recorded_by,
                    p.created_at

                FROM payments p

                JOIN payment_statements ps
                    ON p.statement_id = ps.statement_id

                WHERE ps.farmer_id = %s

                ORDER BY p.payment_date DESC, p.payment_id DESC

            """, (farmer_id,))

            transactions = cursor.fetchall()

            # Format individual payment dates
            for payment in transactions:
                payment["payment_date"] = format_date(
                    payment["payment_date"]
                )

        return render_template(
            "farmer_payment_history.html",
            farmers=farmers,
            farmer_id=farmer_id,
            statements=statements,
            transactions=transactions,
            summary=summary,
            statement_search=statement_search,
            payment_status=payment_status,

            # Also provide summary values individually
            total_net_payable=summary["total_net_payable"],
            total_paid=summary["total_paid"],
            total_advances=summary["total_advances"],
            outstanding=summary["outstanding"]
        )

    finally:
        cursor.close()
        connection.close()





# ==========================================
# SECRETARY REPORT DATA
# ==========================================


def get_secretary_report_data():

    today = date.today()
    default_start = today.replace(day=1)

    dairy_text = request.args.get("dairy_id", "all")
    from_date_text = request.args.get(
        "from_date", default_start.isoformat()
    )
    to_date_text = request.args.get(
        "to_date", today.isoformat()
    )

    # Validate dates
    try:
        start_date = date.fromisoformat(from_date_text)
        end_date = date.fromisoformat(to_date_text)

        if start_date > end_date:
            flash("From Date cannot be after To Date.", "error")
            return None

    except (ValueError, TypeError):
        flash("Please select valid dates.", "error")
        return None

    # Validate dairy
    dairy_id = None

    if dairy_text != "all":
        try:
            dairy_id = int(dairy_text)
        except (ValueError, TypeError):
            flash("Invalid dairy selected.", "error")
            return None

    connection = get_connection()

    if connection is None:
        flash("Database connection failed.", "error")
        return None

    cursor = connection.cursor(dictionary=True)

    try:

        # Load dairies
        cursor.execute("""
            SELECT dairy_id, dairy_name
            FROM dairies
            WHERE created_by_user_id = %s
            ORDER BY dairy_name
        """, (current_user.id,))

        dairies = cursor.fetchall()

        dairy_name = "All Dairies"

        if dairy_id is not None:

            selected_record = next(
                (
                    item for item in dairies
                    if item["dairy_id"] == dairy_id
                ),
                None
            )

            if selected_record is None:
                flash("Selected dairy was not found.", "error")
                return None

            dairy_name = selected_record["dairy_name"]

        # Restrict reports to the current secretary's dairies.
        if dairy_id is not None:
            dairy_filter = " AND f.dairy_id = %s "
            dairy_params = [dairy_id]
        else:
            dairy_filter = """
                AND f.dairy_id IN (
                    SELECT dairy_id
                    FROM dairies
                    WHERE created_by_user_id = %s
                )
            """
            dairy_params = [current_user.id]

        # Active farmer count
        cursor.execute("""
            SELECT COUNT(DISTINCT f.farmer_id) AS total_farmers

            FROM farmers f

            JOIN users u
                ON f.user_id = u.user_id

            WHERE u.is_active = 1
              AND u.role = 'farmer'
        """ + dairy_filter, tuple(dairy_params))

        total_farmers = cursor.fetchone()["total_farmers"]

        # Milk collection summary
        milk_params = [start_date, end_date] + dairy_params

        cursor.execute("""
            SELECT
                COUNT(d.delivery_id) AS total_deliveries,

                COALESCE(SUM(
                    CASE WHEN LOWER(d.status) = 'accepted'
                    THEN d.litres ELSE 0 END
                ), 0) AS accepted_litres,

                COALESCE(SUM(
                    CASE WHEN LOWER(d.status) = 'rejected'
                    THEN d.litres ELSE 0 END
                ), 0) AS rejected_litres,

                COALESCE(SUM(
                    CASE WHEN LOWER(d.status) = 'accepted'
                    THEN d.amount ELSE 0 END
                ), 0) AS total_amount

            FROM deliveries d

            JOIN farmers f
                ON d.farmer_id = f.farmer_id

            WHERE d.delivery_date BETWEEN %s AND %s
        """ + dairy_filter, tuple(milk_params))

        milk_report = cursor.fetchone()

        # Payment statement summary
        statement_params = [start_date, end_date] + dairy_params

        cursor.execute("""
            SELECT
                COUNT(ps.statement_id) AS total_statements,

                COALESCE(SUM(ps.net_payable), 0)
                AS total_net_payable

            FROM payment_statements ps

            JOIN farmers f
                ON ps.farmer_id = f.farmer_id

            WHERE DATE(ps.created_at) BETWEEN %s AND %s
        """ + dairy_filter, tuple(statement_params))

        statement_report = cursor.fetchone()

        # Total payments
        payment_params = [start_date, end_date] + dairy_params

        cursor.execute("""
            SELECT
                COALESCE(SUM(p.amount_paid), 0) AS total_paid

            FROM payments p

            JOIN payment_statements ps
                ON p.statement_id = ps.statement_id

            JOIN farmers f
                ON ps.farmer_id = f.farmer_id

            WHERE DATE(ps.created_at) BETWEEN %s AND %s
        """ + dairy_filter, tuple(payment_params))

        payment_report = cursor.fetchone()

        total_net_payable = float(
            statement_report["total_net_payable"] or 0
        )

        total_paid = float(
            payment_report["total_paid"] or 0
        )

        # Overall report
        report = {
            "total_farmers": total_farmers,
            "total_deliveries": milk_report["total_deliveries"],
            "accepted_litres": float(
                milk_report["accepted_litres"] or 0
            ),
            "rejected_litres": float(
                milk_report["rejected_litres"] or 0
            ),
            "total_collection_amount": float(
                milk_report["total_amount"] or 0
            ),
            "total_statements": statement_report["total_statements"],
            "total_net_payable": total_net_payable,
            "total_paid": total_paid,
            "outstanding_amount": max(
                0, total_net_payable - total_paid
            )
        }

        # Dairy-wise collection comparison
        comparison_params = [start_date, end_date]

        if dairy_id is not None:
            comparison_filter = """
                WHERE da.dairy_id = %s
                  AND da.created_by_user_id = %s
            """
            comparison_params.extend([dairy_id, current_user.id])
        else:
            comparison_filter = """
                WHERE da.created_by_user_id = %s
            """
            comparison_params.append(current_user.id)

        cursor.execute("""
            SELECT
                da.dairy_id,
                da.dairy_name,

                COUNT(d.delivery_id) AS total_deliveries,

                COALESCE(SUM(
                    CASE WHEN LOWER(d.status) = 'accepted'
                    THEN d.litres ELSE 0 END
                ), 0) AS accepted_litres,

                COALESCE(SUM(
                    CASE WHEN LOWER(d.status) = 'rejected'
                    THEN d.litres ELSE 0 END
                ), 0) AS rejected_litres,

                COALESCE(SUM(
                    CASE WHEN LOWER(d.status) = 'accepted'
                    THEN d.amount ELSE 0 END
                ), 0) AS total_amount

            FROM dairies da

            LEFT JOIN farmers f
                ON f.dairy_id = da.dairy_id

            LEFT JOIN deliveries d
                ON d.farmer_id = f.farmer_id
                AND d.delivery_date BETWEEN %s AND %s

            """ + comparison_filter + """

            GROUP BY da.dairy_id, da.dairy_name
            ORDER BY da.dairy_name
        """, tuple(comparison_params))

        dairy_reports = cursor.fetchall()

        # Convert dairy figures to numbers
        for item in dairy_reports:
            item["accepted_litres"] = float(
                item["accepted_litres"] or 0
            )
            item["rejected_litres"] = float(
                item["rejected_litres"] or 0
            )
            item["total_amount"] = float(
                item["total_amount"] or 0
            )

        # Collection trend chart
        chart_params = [start_date, end_date] + dairy_params

        cursor.execute("""
            SELECT
                d.delivery_date,

                COALESCE(SUM(
                    CASE WHEN LOWER(d.status) = 'accepted'
                    THEN d.litres ELSE 0 END
                ), 0) AS accepted,

                COALESCE(SUM(
                    CASE WHEN LOWER(d.status) = 'rejected'
                    THEN d.litres ELSE 0 END
                ), 0) AS rejected

            FROM deliveries d

            JOIN farmers f
                ON d.farmer_id = f.farmer_id

            WHERE d.delivery_date BETWEEN %s AND %s
        """ + dairy_filter + """

            GROUP BY d.delivery_date
            ORDER BY d.delivery_date
        """, tuple(chart_params))

        collection_rows = cursor.fetchall()

        collection_labels = [
            row["delivery_date"].isoformat()
            if hasattr(row["delivery_date"], "isoformat")
            else str(row["delivery_date"])
            for row in collection_rows
        ]

        accepted_data = [
            float(row["accepted"] or 0)
            for row in collection_rows
        ]

        rejected_data = [
            float(row["rejected"] or 0)
            for row in collection_rows
        ]

        return {
            "dairies": dairies,
            "selected_dairy": str(dairy_id) if dairy_id is not None else "all",
            "dairy_name": dairy_name,
            "start_date": start_date,
            "end_date": end_date,
            "total_farmers": total_farmers,
            "milk_report": milk_report,
            "total_net_payable": total_net_payable,
            "total_paid": total_paid,
            "outstanding": report["outstanding_amount"],
            "report": report,
            "dairy_reports": dairy_reports,
            "collection_labels": collection_labels,
            "accepted_data": accepted_data,
            "rejected_data": rejected_data
        }

    finally:
        cursor.close()
        connection.close()


@app.route("/secretary-reports")
@login_required
def secretary_reports():

    if current_user.role != "secretary":
        return "Access denied", 403

    data = get_secretary_report_data()

    if data is None:
        return redirect(url_for("secretary_dashboard"))

    return render_template(
        "secretary_reports.html",

        report=data["report"],

        dairies=data["dairies"],
        selected_dairy=data["selected_dairy"],
        selected_dairy_name=data["dairy_name"],

        start_date=data["start_date"].isoformat(),
        end_date=data["end_date"].isoformat(),

        dairy_reports=data["dairy_reports"],

        collection_labels=data["collection_labels"],
        accepted_data=data["accepted_data"],
        rejected_data=data["rejected_data"],

        payment_net_payable=data["total_net_payable"]
    )

# ==========================================
# EXPORT SECRETARY REPORT PDF
# ==========================================


@app.route("/export-secretary-report-pdf")
@login_required
def export_secretary_report_pdf():

    if current_user.role != "secretary":
        return "Access denied", 403

    data = get_secretary_report_data()

    if data is None:
        return redirect(url_for("secretary_reports"))

    report = data["report"]

    buffer = BytesIO()

    pdf = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=35,
        leftMargin=35,
        topMargin=35,
        bottomMargin=35
    )

    styles = getSampleStyleSheet()
    elements = []

    elements.append(Paragraph(
        "Village Milk Collection System",
        styles["Title"]
    ))

    elements.append(Spacer(1, 10))

    elements.append(Paragraph(
        "Secretary Report & Analytics",
        styles["Heading1"]
    ))

    elements.append(Spacer(1, 10))

    elements.append(Paragraph(
        f"Dairy: {data['dairy_name']}",
        styles["Normal"]
    ))

    elements.append(Paragraph(
        f"From: {data['start_date']} To: {data['end_date']}",
        styles["Normal"]
    ))

    elements.append(Spacer(1, 18))

    summary_data = [
        ["Report Item", "Value"],
        ["Total Active Farmers", str(report["total_farmers"])],
        ["Total Deliveries", str(report["total_deliveries"])],
        ["Accepted Milk (Litres)", f"{report['accepted_litres']:,.2f}"],
        ["Rejected Milk (Litres)", f"{report['rejected_litres']:,.2f}"],
        ["Accepted Milk Amount", f"Rs. {report['total_collection_amount']:,.2f}"],
        ["Payment Statements", str(report["total_statements"])],
        ["Total Net Payable", f"Rs. {report['total_net_payable']:,.2f}"],
        ["Total Paid", f"Rs. {report['total_paid']:,.2f}"],
        ["Outstanding Amount", f"Rs. {report['outstanding_amount']:,.2f}"]
    ]

    summary_table = Table(summary_data, colWidths=[270, 200])

    summary_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#087f5b")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
        ("PADDING", (0, 0), (-1, -1), 8),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("BACKGROUND", (0, 1), (-1, -1), colors.whitesmoke)
    ]))

    elements.append(summary_table)

    # Dairy-wise comparison only for All Dairies
    if data["selected_dairy"] == "all":

        elements.append(Spacer(1, 22))

        elements.append(Paragraph(
            "Dairy-wise Collection Comparison",
            styles["Heading2"]
        ))

        dairy_data = [[
            "Dairy",
            "Accepted (L)",
            "Rejected (L)",
            "Amount (Rs.)"
        ]]

        for item in data["dairy_reports"]:
            dairy_data.append([
                item["dairy_name"],
                f"{item['accepted_litres']:,.2f}",
                f"{item['rejected_litres']:,.2f}",
                f"{item['total_amount']:,.2f}"
            ])

        dairy_table = Table(
            dairy_data,
            colWidths=[150, 100, 100, 120],
            repeatRows=1
        )

        dairy_table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#087f5b")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("PADDING", (0, 0), (-1, -1), 7),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("BACKGROUND", (0, 1), (-1, -1), colors.whitesmoke)
        ]))

        elements.append(dairy_table)

    pdf.build(elements)

    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name="secretary_report.pdf",
        mimetype="application/pdf"
    )


# ==========================================
# EXPORT SECRETARY REPORT EXCEL
# ==========================================


@app.route("/export-secretary-report-excel")
@login_required
def export_secretary_report_excel():

    if current_user.role != "secretary":
        return "Access denied", 403

    data = get_secretary_report_data()

    if data is None:
        return redirect(url_for("secretary_reports"))

    report = data["report"]

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Secretary Report"

    sheet.merge_cells("A1:D1")
    sheet["A1"] = "Village Milk Collection System"

    sheet["A1"].font = Font(
        size=16,
        bold=True,
        color="FFFFFF"
    )

    sheet["A1"].fill = PatternFill(
        start_color="087F5B",
        end_color="087F5B",
        fill_type="solid"
    )

    sheet["A1"].alignment = Alignment(horizontal="center")

    sheet.merge_cells("A2:D2")
    sheet["A2"] = "Secretary Report & Analytics"
    sheet["A2"].font = Font(size=14, bold=True)
    sheet["A2"].alignment = Alignment(horizontal="center")

    sheet.append([])
    sheet.append(["Selected Dairy", data["dairy_name"]])
    sheet.append(["From Date", str(data["start_date"])])
    sheet.append(["To Date", str(data["end_date"])])
    sheet.append([])

    report_data = [
        ["Report Item", "Value"],
        ["Total Active Farmers", report["total_farmers"]],
        ["Total Deliveries", report["total_deliveries"]],
        ["Accepted Milk (Litres)", report["accepted_litres"]],
        ["Rejected Milk (Litres)", report["rejected_litres"]],
        ["Accepted Milk Amount", report["total_collection_amount"]],
        ["Payment Statements", report["total_statements"]],
        ["Total Net Payable", report["total_net_payable"]],
        ["Total Paid", report["total_paid"]],
        ["Outstanding Amount", report["outstanding_amount"]]
    ]

    for row in report_data:
        sheet.append(row)

    # Summary header formatting
    for cell in sheet[8]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill(
            start_color="087F5B",
            end_color="087F5B",
            fill_type="solid"
        )

    # Dairy-wise comparison for All Dairies
    if data["selected_dairy"] == "all":

        sheet.append([])
        sheet.append(["DAIRY-WISE COLLECTION COMPARISON"])
        sheet.merge_cells(
            start_row=sheet.max_row,
            start_column=1,
            end_row=sheet.max_row,
            end_column=4
        )

        sheet.append([
            "Dairy",
            "Accepted Litres",
            "Rejected Litres",
            "Collection Amount"
        ])

        dairy_header_row = sheet.max_row

        for cell in sheet[dairy_header_row]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill(
                start_color="087F5B",
                end_color="087F5B",
                fill_type="solid"
            )

        for item in data["dairy_reports"]:
            sheet.append([
                item["dairy_name"],
                item["accepted_litres"],
                item["rejected_litres"],
                item["total_amount"]
            ])

    # Column widths
    from openpyxl.utils import get_column_letter

    for column_number in range(1, sheet.max_column + 1):

        max_length = 0
        column_letter = get_column_letter(column_number)

        for row_number in range(1, sheet.max_row + 1):
            cell = sheet.cell(
                row=row_number,
                column=column_number
            )

            if cell.value is not None:
                max_length = max(
                    max_length,
                    len(str(cell.value))
                )

        sheet.column_dimensions[column_letter].width = max_length + 5

    buffer = BytesIO()
    workbook.save(buffer)
    buffer.seek(0)

    return send_file(
        buffer,
        as_attachment=True,
        download_name="secretary_report.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )



# --------------------------------------------------
# LOGOUT
# --------------------------------------------------


@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("home"))


@app.after_request
def prevent_cache(response):
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response

# --------------------------------------------------
# RUN APPLICATION
# --------------------------------------------------

if __name__ == "__main__":
    app.run(debug=True)

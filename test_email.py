
import os
import smtplib
from email.message import EmailMessage
from dotenv import load_dotenv

load_dotenv()

SMTP_SERVER = os.getenv("BREVO_SMTP_SERVER")
SMTP_PORT = int(os.getenv("BREVO_SMTP_PORT", "587"))
SMTP_LOGIN = os.getenv("BREVO_SMTP_LOGIN")
SMTP_KEY = os.getenv("BREVO_SMTP_KEY")
SENDER_EMAIL = os.getenv("BREVO_SENDER_EMAIL")

# Enter your own email address to receive the test
RECEIVER_EMAIL = "appumaharaj710@gmail.com"

msg = EmailMessage()
msg["Subject"] = "Village Milk Collection - Email Test"
msg["From"] = SENDER_EMAIL
msg["To"] = RECEIVER_EMAIL
msg.set_content(
    "Hello! Your Village Milk Collection System "
    "email service is working successfully."
)

try:
    with smtplib.SMTP(SMTP_SERVER, SMTP_PORT) as server:
        server.starttls()
        server.login(SMTP_LOGIN, SMTP_KEY)
        server.send_message(msg)

    print("Test email sent successfully!")

except Exception as e:
    print("Email sending failed:", e)

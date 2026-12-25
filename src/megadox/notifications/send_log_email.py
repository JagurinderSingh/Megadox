"""Send the daily Megadox execution log report over Gmail SMTP SSL."""

import os
import smtplib
import ssl
import sys
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from dotenv import load_dotenv

from megadox.core.dates import format_nse_date

SMTP_SERVER = "smtp.gmail.com"
SMTP_PORT = 465


def get_log_file_path(formatted_date: str | None = None) -> Path:
    """Return the expected log file path for the given DD-MM-YYYY date (default: today IST)."""
    date_str = formatted_date or format_nse_date()
    project_root = Path(__file__).resolve().parents[3]
    raw_log_dir = (os.getenv("LOG_DIR") or "").strip()
    log_dir = Path(raw_log_dir) if raw_log_dir else project_root / "logs"
    return log_dir / f"fetch_log_{date_str}.md"


def send_log_email() -> int:
    """Validate credentials, attach today's IST log if present, and send the email."""
    load_dotenv()

    sender_email = (os.getenv("sender_email") or "").strip()
    receiver_email = (os.getenv("receiver_email") or "").strip()
    app_password = (os.getenv("email_app_password") or "").strip()

    missing = [
        name
        for name, val in [
            ("sender_email", sender_email),
            ("receiver_email", receiver_email),
            ("email_app_password", app_password),
        ]
        if not val
    ]
    if missing:
        print(f"Error: Missing required email environment variables: {', '.join(missing)}")
        return 1

    message = MIMEMultipart()
    message["From"] = sender_email
    message["To"] = receiver_email
    message["Subject"] = "Megadox Automated Log Report"

    body_text = (
        "This is an automated email from Megadox with the latest execution logs "
        "of the data ingestion pipeline."
    )
    message.attach(MIMEText(body_text, "plain"))

    file_path = get_log_file_path()
    try:
        with open(file_path, "rb") as f:
            file_data = f.read()
        attachment = MIMEApplication(file_data, _subtype="octet-stream")
        attachment.add_header(
            "Content-Disposition",
            f"attachment; filename={file_path.name}",
        )
        message.attach(attachment)
        print(f"Successfully attached: {file_path.name}")
    except FileNotFoundError:
        print(f"Warning: Log file at {file_path} was not found. Sending email without attachment.")

    try:
        context = ssl.create_default_context()
        with smtplib.SMTP_SSL(SMTP_SERVER, SMTP_PORT, context=context) as server:
            server.login(sender_email, app_password)
            server.sendmail(sender_email, receiver_email, message.as_string())
        print("Email sent successfully!")
        return 0
    except Exception as exc:
        print(f"Error sending email: {exc}")
        return 1


if __name__ == "__main__":
    sys.exit(send_log_email())

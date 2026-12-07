import os
import re
import smtplib
import ssl

from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

from dotenv import load_dotenv


load_dotenv()

SMTP_TIMEOUT_SECONDS = 15

EMAIL_ADDRESS = os.getenv("EMAIL_ADDRESS")
EMAIL_APP_PASSWORD = os.getenv("EMAIL_APP_PASSWORD")


def validate_recipient_email(value: str) -> str:
    if not isinstance(value, str) or not value.isascii() or len(value) > 254:
        raise ValueError("수신 이메일 형식이 올바르지 않습니다.")
    local, sep, domain = value.rpartition("@")
    if not sep or len(local) > 64 or not re.fullmatch(r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*", local):
        raise ValueError("수신 이메일 형식이 올바르지 않습니다.")
    labels = domain.split(".")
    if len(labels) < 2 or any(not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label) for label in labels):
        raise ValueError("수신 이메일 형식이 올바르지 않습니다.")
    return value


def send_briefing_email(subject: str, body: str, *, recipient_email: str | None = None):
    if not EMAIL_ADDRESS:
        raise ValueError("EMAIL_ADDRESS가 설정되지 않았습니다.")

    if not EMAIL_APP_PASSWORD:
        raise ValueError("EMAIL_APP_PASSWORD가 설정되지 않았습니다.")

    recipient = validate_recipient_email(EMAIL_ADDRESS if recipient_email is None else recipient_email)

    msg = MIMEMultipart()

    msg["From"] = EMAIL_ADDRESS
    msg["To"] = recipient
    msg["Subject"] = subject

    msg.attach(
        MIMEText(
            body,
            "plain",
            "utf-8",
        )
    )

    with smtplib.SMTP("smtp.gmail.com", 587, timeout=SMTP_TIMEOUT_SECONDS) as server:
        server.starttls(context=ssl.create_default_context())

        server.login(
            EMAIL_ADDRESS,
            EMAIL_APP_PASSWORD,
        )

        server.send_message(msg)

    print("이메일 발송 완료")

"""Celery worker: emails that should not hold up an API response.

The API queues a task in Redis and returns; this separate process sends the
email. Run it with:
    celery -A app.worker worker --loglevel=info --pool=solo
(--pool=solo is the simplest pool on Windows.)

Delivery is at-least-once: with acks_late, a task whose worker dies is run again,
so an email can occasionally be sent twice. That is better than never.
"""
import smtplib
from email.message import EmailMessage

from celery import Celery

from app.config import settings

celery_app = Celery("routepulse", broker=settings.REDIS_URL, backend=settings.REDIS_URL)
celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_ignore_result=True,
    broker_connection_retry_on_startup=True,
)


def send_email(to: str, subject: str, body: str) -> None:
    if not settings.SMTP_HOST:
        print(f"[EMAIL] to={to} | {subject} | {body}", flush=True)
        return
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = settings.EMAIL_FROM, to, subject
    msg.set_content(body)
    with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as smtp:
        if settings.SMTP_USER:
            smtp.starttls()
            smtp.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
        smtp.send_message(msg)


RETRY = dict(autoretry_for=(OSError, smtplib.SMTPException), max_retries=3, default_retry_delay=5)


@celery_app.task(**RETRY)
def send_otp_email(to: str, tracking_code: str, code: str):
    minutes = settings.OTP_TTL_SECONDS // 60
    send_email(to, f"Delivery code for {tracking_code}", f"OTP: {code} (valid {minutes} minutes)")


@celery_app.task(**RETRY)
def send_status_email(to: str, tracking_code: str, status: str):
    send_email(to, f"Shipment {tracking_code}", f"Status: {status}")

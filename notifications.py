"""Shared email notification module for all MVPs.

Sends admin notifications via SMTP when key events happen
(new signup, subscription, etc.). Configure with env vars:

  NOTIFICATION_EMAIL  - where to send alerts (required)
  SMTP_HOST           - SMTP server (default: smtp.gmail.com)
  SMTP_PORT           - SMTP port (default: 587)
  SMTP_USER           - SMTP login email
  SMTP_PASS           - SMTP password / app password

If SMTP is not configured, notifications are logged to stdout.
"""

import os
import smtplib
import logging
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime, timezone

logger = logging.getLogger("notifications")

NOTIFICATION_EMAIL = os.environ.get("NOTIFICATION_EMAIL", "")
SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASS = os.environ.get("SMTP_PASS", "")


def _smtp_configured():
    return all([NOTIFICATION_EMAIL, SMTP_USER, SMTP_PASS])


def send_notification(subject: str, body_html: str, app_name: str = "DeliveryMargin"):
    full_subject = f"[{app_name}] {subject}"

    if not NOTIFICATION_EMAIL:
        logger.info("No NOTIFICATION_EMAIL set — skipping: %s", full_subject)
        return False

    if not _smtp_configured():
        logger.info("SMTP not configured — logging notification: %s", full_subject)
        print(f"[NOTIFICATION] {full_subject}: {body_html[:200]}")
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = full_subject
    msg["From"] = SMTP_USER
    msg["To"] = NOTIFICATION_EMAIL
    msg.attach(MIMEText(body_html, "html"))

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as server:
            server.starttls()
            server.login(SMTP_USER, SMTP_PASS)
            server.sendmail(SMTP_USER, [NOTIFICATION_EMAIL], msg.as_string())
        logger.info("Notification sent: %s", full_subject)
        return True
    except Exception as e:
        logger.error("Failed to send notification: %s — %s", full_subject, e)
        return False


def notify_new_signup(email: str, business_name: str, app_name: str = "DeliveryMargin"):
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    send_notification(
        subject=f"New signup: {email}",
        body_html=f"""
        <h2>New User Registered</h2>
        <table style="border-collapse:collapse;">
            <tr><td style="padding:4px 12px;font-weight:bold;">App</td><td style="padding:4px 12px;">{app_name}</td></tr>
            <tr><td style="padding:4px 12px;font-weight:bold;">Email</td><td style="padding:4px 12px;">{email}</td></tr>
            <tr><td style="padding:4px 12px;font-weight:bold;">Business</td><td style="padding:4px 12px;">{business_name or '(not provided)'}</td></tr>
            <tr><td style="padding:4px 12px;font-weight:bold;">Time</td><td style="padding:4px 12px;">{now}</td></tr>
        </table>
        """,
        app_name=app_name,
    )


def notify_subscription(email: str, plan: str, app_name: str = "DeliveryMargin"):
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    send_notification(
        subject=f"New subscription: {email} → {plan}",
        body_html=f"""
        <h2>New Subscription!</h2>
        <table style="border-collapse:collapse;">
            <tr><td style="padding:4px 12px;font-weight:bold;">App</td><td style="padding:4px 12px;">{app_name}</td></tr>
            <tr><td style="padding:4px 12px;font-weight:bold;">Email</td><td style="padding:4px 12px;">{email}</td></tr>
            <tr><td style="padding:4px 12px;font-weight:bold;">Plan</td><td style="padding:4px 12px;">{plan}</td></tr>
            <tr><td style="padding:4px 12px;font-weight:bold;">Time</td><td style="padding:4px 12px;">{now}</td></tr>
        </table>
        """,
        app_name=app_name,
    )


def notify_analysis_run(email: str, detail: str, app_name: str = "DeliveryMargin"):
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    send_notification(
        subject=f"AI Analysis run by {email}",
        body_html=f"""
        <h2>AI Analysis Triggered</h2>
        <table style="border-collapse:collapse;">
            <tr><td style="padding:4px 12px;font-weight:bold;">App</td><td style="padding:4px 12px;">{app_name}</td></tr>
            <tr><td style="padding:4px 12px;font-weight:bold;">User</td><td style="padding:4px 12px;">{email}</td></tr>
            <tr><td style="padding:4px 12px;font-weight:bold;">Detail</td><td style="padding:4px 12px;">{detail}</td></tr>
            <tr><td style="padding:4px 12px;font-weight:bold;">Time</td><td style="padding:4px 12px;">{now}</td></tr>
        </table>
        """,
        app_name=app_name,
    )

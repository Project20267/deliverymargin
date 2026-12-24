import html
import os
import json
import logging
from datetime import datetime, timedelta, timezone
from urllib.request import Request as URLRequest, urlopen
from urllib.error import URLError

logger = logging.getLogger(__name__)

BREVO_API_KEY = os.getenv("BREVO_API_KEY", "")
SENDER_EMAIL = os.getenv("BREVO_SENDER_EMAIL", "julesp.charrier75@gmail.com")
SENDER_NAME = os.getenv("BREVO_SENDER_NAME", "FoodTech SaaS")
BREVO_API_URL = "https://api.brevo.com/v3"


def _brevo_request(endpoint: str, payload: dict) -> dict | None:
    if not BREVO_API_KEY:
        logger.warning("BREVO_API_KEY not set, skipping email")
        return None
    data = json.dumps(payload).encode()
    req = URLRequest(f"{BREVO_API_URL}/{endpoint}", data=data, method="POST")
    req.add_header("api-key", BREVO_API_KEY)
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "application/json")
    try:
        with urlopen(req, timeout=10) as resp:
            return json.loads(resp.read())
    except URLError as e:
        logger.error("Brevo API error: %s", e)
        return None


def send_welcome_email(to_email: str, app_name: str, app_url: str):
    html_body = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto;padding:20px">
      <h1 style="color:#1a1a1a;font-size:24px">Welcome to {app_name}!</h1>
      <p style="color:#333;font-size:16px;line-height:1.6">
        Thanks for signing up. You're now on the list to get early access,
        tips, and exclusive updates.
      </p>
      <p style="color:#333;font-size:16px;line-height:1.6">
        Here's what happens next:
      </p>
      <ul style="color:#333;font-size:16px;line-height:1.8">
        <li>We'll send you a quick-start guide within 24 hours</li>
        <li>You'll get weekly tips on saving time and money</li>
        <li>Early access to new features before anyone else</li>
      </ul>
      <div style="text-align:center;margin:30px 0">
        <a href="{app_url}" style="background:#2563eb;color:#fff;padding:14px 28px;
           text-decoration:none;border-radius:8px;font-size:16px;font-weight:600">
          Get Started Now
        </a>
      </div>
      <p style="color:#666;font-size:14px;line-height:1.6">
        Questions? Just reply to this email &mdash; we read every message.
      </p>
      <hr style="border:none;border-top:1px solid #eee;margin:30px 0">
      <p style="color:#999;font-size:12px">
        You're receiving this because you signed up at {app_name}.
        <a href="{app_url}" style="color:#999">{app_url}</a>
      </p>
    </div>
    """
    return _brevo_request("smtp/email", {
        "sender": {"name": app_name, "email": SENDER_EMAIL},
        "to": [{"email": to_email}],
        "subject": f"Welcome to {app_name} — Let's get started!",
        "htmlContent": html_body,
    })


def send_tips_email(to_email: str, app_name: str, app_url: str):
    html_body = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto;padding:20px">
      <h1 style="color:#1a1a1a;font-size:24px">3 Quick Wins for Your Business</h1>
      <p style="color:#333;font-size:16px;line-height:1.6">
        Hi! It's been a few days since you signed up for {app_name}. Here are
        three things you can do right now to save money:
      </p>
      <div style="background:#f8fafc;border-radius:12px;padding:20px;margin:20px 0">
        <p style="color:#333;font-size:15px;line-height:1.6;margin:0 0 12px">
          <strong>1. Run a quick audit</strong> &mdash; Start your free trial and
          upload your first batch of data. Most users find savings within 5 minutes.
        </p>
        <p style="color:#333;font-size:15px;line-height:1.6;margin:0 0 12px">
          <strong>2. Check your top expenses</strong> &mdash; Focus on your three
          biggest cost categories first. That's where the biggest savings hide.
        </p>
        <p style="color:#333;font-size:15px;line-height:1.6;margin:0">
          <strong>3. Set up alerts</strong> &mdash; Get notified when costs spike
          so you can act before they eat into your margins.
        </p>
      </div>
      <div style="text-align:center;margin:30px 0">
        <a href="{app_url}" style="background:#2563eb;color:#fff;padding:14px 28px;
           text-decoration:none;border-radius:8px;font-size:16px;font-weight:600">
          Start My Free Trial
        </a>
      </div>
      <hr style="border:none;border-top:1px solid #eee;margin:30px 0">
      <p style="color:#999;font-size:12px">
        You're receiving this because you signed up at {app_name}.
        <a href="{app_url}" style="color:#999">{app_url}</a>
      </p>
    </div>
    """
    scheduled = (datetime.now(timezone.utc) + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return _brevo_request("smtp/email", {
        "sender": {"name": app_name, "email": SENDER_EMAIL},
        "to": [{"email": to_email}],
        "subject": f"3 quick wins to save money with {app_name}",
        "htmlContent": html_body,
        "scheduledAt": scheduled,
    })


def send_trial_reminder(to_email: str, app_name: str, app_url: str):
    html_body = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto;padding:20px">
      <h1 style="color:#1a1a1a;font-size:24px">Your free trial is waiting</h1>
      <p style="color:#333;font-size:16px;line-height:1.6">
        A week ago you signed up for {app_name} &mdash; but you haven't started
        your free trial yet. No worries, it's still there for you.
      </p>
      <p style="color:#333;font-size:16px;line-height:1.6">
        Here's what other food service businesses discovered in their first week:
      </p>
      <ul style="color:#333;font-size:16px;line-height:1.8">
        <li>Use code <strong>LAUNCH20</strong> for 20% off your first month</li>
        <li>Setup time: <strong>under 5 minutes</strong></li>
        <li>No credit card required</li>
      </ul>
      <div style="text-align:center;margin:30px 0">
        <a href="{app_url}" style="background:#2563eb;color:#fff;padding:14px 28px;
           text-decoration:none;border-radius:8px;font-size:16px;font-weight:600">
          Start My Free Trial Now
        </a>
      </div>
      <p style="color:#666;font-size:14px;line-height:1.6">
        Questions? Just reply to this email. We're here to help.
      </p>
      <hr style="border:none;border-top:1px solid #eee;margin:30px 0">
      <p style="color:#999;font-size:12px">
        You're receiving this because you signed up at {app_name}.
        <a href="{app_url}" style="color:#999">{app_url}</a>
      </p>
    </div>
    """
    scheduled = (datetime.now(timezone.utc) + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    return _brevo_request("smtp/email", {
        "sender": {"name": app_name, "email": SENDER_EMAIL},
        "to": [{"email": to_email}],
        "subject": f"Your {app_name} free trial is still waiting",
        "htmlContent": html_body,
        "scheduledAt": scheduled,
    })


def send_contact_email(from_email: str, name: str, message: str, app_name: str):
    html_body = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto;padding:20px">
      <h2 style="color:#1a1a1a">New message from {app_name}</h2>
      <p><strong>From:</strong> {html.escape(name)} ({html.escape(from_email)})</p>
      <p><strong>Message:</strong></p>
      <div style="background:#f5f5f5;padding:15px;border-radius:8px;white-space:pre-wrap">{html.escape(message)}</div>
    </div>
    """
    return _brevo_request("smtp/email", {
        "sender": {"name": SENDER_NAME, "email": SENDER_EMAIL},
        "to": [{"email": SENDER_EMAIL, "name": SENDER_NAME}],
        "replyTo": {"email": from_email, "name": name},
        "subject": f"[{app_name}] Contact from {name}",
        "htmlContent": html_body,
    })


def send_trial_onboarding(to_email: str, user_name: str, app_name: str, app_url: str):
    html_body = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto;padding:20px">
      <h1 style="color:#1a1a1a;font-size:24px">Welcome to {app_name}, {html.escape(user_name)}!</h1>
      <p style="color:#333;font-size:16px;line-height:1.6">Your 7-day free trial is now active. Here's how to get the most out of it:</p>
      <div style="background:#f0fdf4;border-radius:12px;padding:20px;margin:20px 0">
        <p style="color:#166534;font-size:15px;line-height:1.6;margin:0 0 12px"><strong>Step 1:</strong> Enter your delivery orders from UberEats, DoorDash, or Grubhub</p>
        <p style="color:#166534;font-size:15px;line-height:1.6;margin:0 0 12px"><strong>Step 2:</strong> See your real margin after platform fees and commissions</p>
        <p style="color:#166534;font-size:15px;line-height:1.6;margin:0"><strong>Step 3:</strong> Find which orders actually make you money</p>
      </div>
      <div style="text-align:center;margin:30px 0">
        <a href="{app_url}" style="background:#16a34a;color:#fff;padding:14px 28px;text-decoration:none;border-radius:8px;font-size:16px;font-weight:600">Go to My Dashboard</a>
      </div>
      <div style="background:#fef3c7;border-radius:8px;padding:12px 16px;margin:20px 0;border:1px solid #fcd34d">
        <p style="color:#92400e;font-size:14px;margin:0">🎉 <strong>Launch offer:</strong> Use code <strong style="font-family:monospace;letter-spacing:1px">LAUNCH20</strong> for 20% off when you upgrade.</p>
      </div>
      <p style="color:#666;font-size:14px">Need help? Just reply to this email.</p>
      <hr style="border:none;border-top:1px solid #eee;margin:30px 0">
      <p style="color:#999;font-size:12px">You're receiving this because you created an account at {app_name}.</p>
    </div>
    """
    return _brevo_request("smtp/email", {
        "sender": {"name": app_name, "email": SENDER_EMAIL},
        "to": [{"email": to_email}],
        "subject": f"Your {app_name} trial is live — here's how to start",
        "htmlContent": html_body,
    })


def send_trial_ending_email(to_email: str, user_name: str, days_left: int, app_name: str, app_url: str):
    html_body = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto;padding:20px">
      <h1 style="color:#1a1a1a;font-size:24px">Your {app_name} trial ends in {days_left} day{'s' if days_left != 1 else ''}</h1>
      <p style="color:#333;font-size:16px;line-height:1.6">Hi {html.escape(user_name)}, your free trial is almost over. Subscribe now to:</p>
      <ul style="color:#333;font-size:16px;line-height:1.8">
        <li><strong>Keep all your data</strong> &mdash; everything you've entered stays safe</li>
        <li><strong>Unlock unlimited usage</strong> &mdash; no more trial limits</li>
        <li><strong>Get 20% off</strong> &mdash; use code <strong>LAUNCH20</strong> for 20% off your first month</li>
      </ul>
      <div style="text-align:center;margin:30px 0">
        <a href="{app_url}/billing" style="background:#dc2626;color:#fff;padding:14px 28px;text-decoration:none;border-radius:8px;font-size:16px;font-weight:600">Subscribe Now</a>
      </div>
      <hr style="border:none;border-top:1px solid #eee;margin:30px 0">
      <p style="color:#999;font-size:12px">You're receiving this because you created an account at {app_name}.</p>
    </div>
    """
    return _brevo_request("smtp/email", {
        "sender": {"name": app_name, "email": SENDER_EMAIL},
        "to": [{"email": to_email}],
        "subject": f"⏰ {days_left} day{'s' if days_left != 1 else ''} left on your {app_name} trial",
        "htmlContent": html_body,
    })


def send_trial_expired_email(to_email: str, user_name: str, app_name: str, app_url: str, promo_code: str = ""):
    promo_html = ""
    if promo_code:
        promo_html = f"""
      <div style="background:#fef3c7;border:2px dashed #f59e0b;border-radius:12px;padding:20px;margin:20px 0;text-align:center">
        <p style="color:#92400e;font-size:18px;font-weight:bold;margin:0 0 8px">Special offer: 20% off your first month!</p>
        <p style="color:#92400e;font-size:14px;margin:0">Use code <strong style="font-size:20px;letter-spacing:2px">{html.escape(promo_code)}</strong> at checkout</p>
      </div>"""
    html_body = f"""
    <div style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto;padding:20px">
      <h1 style="color:#1a1a1a;font-size:24px">Your {app_name} trial has ended</h1>
      <p style="color:#333;font-size:16px;line-height:1.6">Hi {html.escape(user_name)}, your free trial has expired. But don't worry &mdash; all your data is still saved and waiting for you.</p>
      {promo_html}
      <p style="color:#333;font-size:16px;line-height:1.6">Subscribe today to pick up right where you left off:</p>
      <div style="text-align:center;margin:30px 0">
        <a href="{app_url}/billing" style="background:#16a34a;color:#fff;padding:14px 28px;text-decoration:none;border-radius:8px;font-size:16px;font-weight:600">View Plans &amp; Subscribe</a>
      </div>
      <hr style="border:none;border-top:1px solid #eee;margin:30px 0">
      <p style="color:#999;font-size:12px">You're receiving this because you created an account at {app_name}.</p>
    </div>
    """
    return _brevo_request("smtp/email", {
        "sender": {"name": app_name, "email": SENDER_EMAIL},
        "to": [{"email": to_email}],
        "subject": f"Your {app_name} trial ended — here's a special offer",
        "htmlContent": html_body,
    })


def add_contact(email: str, app_name: str):
    return _brevo_request("contacts", {
        "email": email,
        "attributes": {"APP_SOURCE": app_name},
        "updateEnabled": True,
    })

import os
import json
import logging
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
    html = f"""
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
        "htmlContent": html,
    })


def add_contact(email: str, app_name: str):
    return _brevo_request("contacts", {
        "email": email,
        "attributes": {"APP_SOURCE": app_name},
        "updateEnabled": True,
    })

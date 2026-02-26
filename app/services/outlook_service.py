"""
outlook_service.py
──────────────────
All Microsoft Graph API calls: emails, calendar events, and sending mail.

Microsoft Graph base URL: https://graph.microsoft.com/v1.0
Documentation: https://learn.microsoft.com/en-us/graph/overview
"""

import re
import logging
from datetime import datetime, timedelta
import requests
from flask import current_app

logger = logging.getLogger(__name__)

GRAPH_BASE = "https://graph.microsoft.com/v1.0"


def _headers(access_token: str) -> dict:
    """Build the standard Authorization header for Graph API calls."""
    return {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }


def _html_to_text(html: str) -> str:
    """Strip HTML tags to get plain text. No external lib needed."""
    text = re.sub(r"<[^>]+>", " ", html)          # remove tags
    text = re.sub(r"&nbsp;", " ", text)            # HTML entities
    text = re.sub(r"&amp;",  "&", text)
    text = re.sub(r"&lt;",   "<", text)
    text = re.sub(r"&gt;",   ">", text)
    text = re.sub(r"\s{2,}", " ", text).strip()    # collapse whitespace
    return text


# ── Email Reading ─────────────────────────────────────────────────────────────

def fetch_latest_emails(access_token: str, count: int = 10) -> list[dict]:
    """
    Fetch the latest `count` emails from the user's inbox.

    Graph endpoint: GET /me/messages
    We select only the fields we need to minimise payload size.
    """
    url = f"{GRAPH_BASE}/me/messages"
    params = {
        "$top": count,
        "$orderby": "receivedDateTime desc",
        "$select": (
            "id,subject,from,receivedDateTime,"
            "bodyPreview,body,isRead"
        ),
        "$filter": "isRead eq false",   # only unread emails
    }

    resp = requests.get(url, headers=_headers(access_token), params=params, timeout=20)
    resp.raise_for_status()

    emails = []
    for msg in resp.json().get("value", []):
        body_html = msg.get("body", {}).get("content", "")
        emails.append({
            "id":        msg["id"],
            "subject":   msg.get("subject", "(No Subject)"),
            "sender_email": msg.get("from", {}).get("emailAddress", {}).get("address", ""),
            "sender_name":  msg.get("from", {}).get("emailAddress", {}).get("name", ""),
            "received_at":  msg.get("receivedDateTime"),
            "body":      _html_to_text(body_html) or msg.get("bodyPreview", ""),
        })
    return emails


def mark_email_as_read(access_token: str, message_id: str):
    """Mark an Outlook email as read after processing."""
    url = f"{GRAPH_BASE}/me/messages/{message_id}"
    requests.patch(url, headers=_headers(access_token),
                   json={"isRead": True}, timeout=10)


# ── Calendar Events ───────────────────────────────────────────────────────────

def get_calendar_view(access_token: str, start: datetime, end: datetime) -> list[dict]:
    """
    Fetch existing calendar events between start and end times.
    Used for conflict detection.

    Graph endpoint: GET /me/calendarView
    """
    url = f"{GRAPH_BASE}/me/calendarView"
    params = {
        "startDateTime": start.strftime("%Y-%m-%dT%H:%M:%S"),
        "endDateTime":   end.strftime("%Y-%m-%dT%H:%M:%S"),
        "$select": "id,subject,start,end",
    }
    resp = requests.get(url, headers=_headers(access_token), params=params, timeout=20)
    resp.raise_for_status()
    return resp.json().get("value", [])


def check_conflict(access_token: str, start: datetime, end: datetime) -> bool:
    """Return True if there is any existing event overlapping [start, end]."""
    events = get_calendar_view(access_token, start, end)
    return len(events) > 0


def find_next_free_slot(access_token: str, preferred_start: datetime,
                        duration_minutes: int = 30) -> tuple[datetime, datetime]:
    """
    Walk forward in 30-minute increments until a free working-hours slot is found.
    Working hours: 09:00 – 17:30, Monday – Friday.
    """
    slot_start = preferred_start

    for _ in range(48):  # look at most 48 slots (24 hours) ahead
        slot_end = slot_start + timedelta(minutes=duration_minutes)

        # Skip non-working hours
        if slot_start.weekday() >= 5:               # Sat/Sun → jump to Monday
            days_ahead = 7 - slot_start.weekday()
            slot_start = slot_start.replace(hour=9, minute=0, second=0) + timedelta(days=days_ahead)
            continue
        if slot_start.hour < 9:
            slot_start = slot_start.replace(hour=9, minute=0, second=0)
            continue
        if slot_end.hour > 17 or (slot_end.hour == 17 and slot_end.minute > 30):
            # Move to next day
            slot_start = (slot_start + timedelta(days=1)).replace(hour=9, minute=0, second=0)
            continue

        if not check_conflict(access_token, slot_start, slot_end):
            return slot_start, slot_end

        slot_start += timedelta(minutes=30)

    # Fallback: return original requested slot even if conflict exists
    return preferred_start, preferred_start + timedelta(minutes=duration_minutes)


def create_calendar_event(access_token: str, subject: str,
                           start: datetime, end: datetime,
                           body: str = "") -> str:
    """
    Create a new Outlook Calendar event.

    Graph endpoint: POST /me/events
    Returns the Outlook event ID.
    """
    url = f"{GRAPH_BASE}/me/events"
    payload = {
        "subject": subject,
        "body": {"contentType": "Text", "content": body},
        "start": {
            "dateTime": start.strftime("%Y-%m-%dT%H:%M:%S"),
            "timeZone": "UTC",
        },
        "end": {
            "dateTime": end.strftime("%Y-%m-%dT%H:%M:%S"),
            "timeZone": "UTC",
        },
        "isReminderOn": True,
        "reminderMinutesBeforeStart": 15,
    }
    resp = requests.post(url, headers=_headers(access_token), json=payload, timeout=20)
    resp.raise_for_status()
    return resp.json()["id"]


def update_calendar_event(access_token: str, event_id: str,
                           start: datetime, end: datetime):
    """Update start/end time of an existing Outlook Calendar event."""
    url = f"{GRAPH_BASE}/me/events/{event_id}"
    payload = {
        "start": {"dateTime": start.strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": "UTC"},
        "end":   {"dateTime": end.strftime("%Y-%m-%dT%H:%M:%S"),   "timeZone": "UTC"},
    }
    resp = requests.patch(url, headers=_headers(access_token), json=payload, timeout=20)
    resp.raise_for_status()


def delete_calendar_event(access_token: str, event_id: str):
    """Delete a calendar event by Outlook event ID."""
    url = f"{GRAPH_BASE}/me/events/{event_id}"
    requests.delete(url, headers=_headers(access_token), timeout=20)


# ── Send Email ────────────────────────────────────────────────────────────────

def send_completion_email(access_token: str, to_email: str,
                           to_name: str, task_summary: str,
                           action_item: str):
    """
    Send a completion notification to the original email sender.

    Graph endpoint: POST /me/sendMail
    """
    url = f"{GRAPH_BASE}/me/sendMail"
    payload = {
        "message": {
            "subject": f"✅ Task Completed: {action_item[:80]}",
            "body": {
                "contentType": "HTML",
                "content": f"""
<p>Hi {to_name or 'there'},</p>
<p>This is an automated notification from the AI Executive Secretary.</p>
<p><strong>Task Summary:</strong><br>{task_summary}</p>
<p><strong>Action Completed:</strong><br>{action_item}</p>
<p>The task has been marked as <strong>Completed</strong> in our system.</p>
<br>
<p>Best regards,<br><em>AI Executive Secretary Agent</em></p>
""",
            },
            "toRecipients": [
                {"emailAddress": {"address": to_email, "name": to_name}}
            ],
        },
        "saveToSentItems": True,
    }
    resp = requests.post(url, headers=_headers(access_token), json=payload, timeout=20)
    resp.raise_for_status()
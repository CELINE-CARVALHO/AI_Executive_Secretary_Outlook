"""
routes.py
─────────
Two Flask Blueprints:

  auth_bp  — handles OAuth 2.0 login / callback / logout
  main_bp  — dashboard, email polling, task approval, completion

OAuth 2.0 Authorization Code Flow (MSAL):
  1. /auth/login      → redirect to Microsoft
  2. /auth/callback   → exchange code for tokens, save user
  3. All protected routes check session["user_id"]
"""

import urllib.parse
import secrets
from datetime import datetime, timedelta

import requests
from flask import (Blueprint, render_template, redirect, url_for,
                   request, session, jsonify, flash, current_app)

from app import db
from app.models import User, Task, CalendarEvent
from app.services import outlook_service, scheduler_service

auth_bp = Blueprint("auth", __name__)
main_bp = Blueprint("main", __name__)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _current_user() -> User | None:
    user_id = session.get("user_id")
    return User.query.get(user_id) if user_id else None


def _require_login(func):
    """Decorator: redirect to login if no active session."""
    from functools import wraps
    @wraps(func)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("auth.login"))
        return func(*args, **kwargs)
    return wrapper


def _refresh_token_if_needed(user: User):
    """
    If the access token has expired, use the refresh token to get a new one.
    This keeps the session alive without forcing the user to re-login.
    """
    if user.token_expires_at and datetime.utcnow() >= user.token_expires_at:
        token_url = (
            f"https://login.microsoftonline.com/"
            f"{current_app.config['TENANT_ID']}/oauth2/v2.0/token"
        )
        data = {
            "client_id":     current_app.config["CLIENT_ID"],
            "client_secret": current_app.config["CLIENT_SECRET"],
            "grant_type":    "refresh_token",
            "refresh_token": user.refresh_token,
            "scope":         " ".join(current_app.config["SCOPES"]),
        }
        resp = requests.post(token_url, data=data, timeout=20)
        resp.raise_for_status()
        token_data = resp.json()

        user.access_token = token_data["access_token"]
        user.refresh_token = token_data.get("refresh_token", user.refresh_token)
        user.token_expires_at = (
            datetime.utcnow() + timedelta(seconds=token_data["expires_in"] - 60)
        )
        db.session.commit()


# ── Auth Routes ───────────────────────────────────────────────────────────────

@auth_bp.route("/login")
def login():
    """Step 1: Redirect user to Microsoft's authorization endpoint."""
    state = secrets.token_urlsafe(16)
    session["oauth_state"] = state

    params = {
        "client_id":     current_app.config["CLIENT_ID"],
        "response_type": "code",
        "redirect_uri":  current_app.config["REDIRECT_URI"],
        "scope":         " ".join(current_app.config["SCOPES"]),
        "state":         state,
        "response_mode": "query",
        "prompt":        "select_account",
    }
    auth_url = (
        f"{current_app.config['AUTHORITY']}/oauth2/v2.0/authorize?"
        + urllib.parse.urlencode(params)
    )
    return redirect(auth_url)


@auth_bp.route("/callback")
def callback():
    """Step 2: Microsoft redirects here with an authorization code."""
    # CSRF protection — verify state matches
    if request.args.get("state") != session.pop("oauth_state", None):
        return "State mismatch. Possible CSRF attack.", 400

    error = request.args.get("error")
    if error:
        return f"OAuth error: {error} — {request.args.get('error_description')}", 400

    code = request.args.get("code")
    if not code:
        return "No authorization code received.", 400

    # Exchange code for tokens
    token_url = (
        f"{current_app.config['AUTHORITY']}/oauth2/v2.0/token"
    )
    data = {
        "client_id":     current_app.config["CLIENT_ID"],
        "client_secret": current_app.config["CLIENT_SECRET"],
        "grant_type":    "authorization_code",
        "code":          code,
        "redirect_uri":  current_app.config["REDIRECT_URI"],
        "scope":         " ".join(current_app.config["SCOPES"]),
    }
    resp = requests.post(token_url, data=data, timeout=20)
    resp.raise_for_status()
    token_data = resp.json()

    access_token  = token_data["access_token"]
    refresh_token = token_data.get("refresh_token")
    expires_in    = token_data.get("expires_in", 3600)

    # Fetch user profile from Graph API
    profile = requests.get(
        "https://graph.microsoft.com/v1.0/me",
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=15,
    ).json()

    ms_id = profile["id"]
    user = User.query.filter_by(ms_user_id=ms_id).first()

    if not user:
        user = User(
            ms_user_id=ms_id,
            email=profile.get("mail") or profile.get("userPrincipalName"),
            display_name=profile.get("displayName"),
        )
        db.session.add(user)

    user.access_token = access_token
    user.refresh_token = refresh_token
    user.token_expires_at = (
        datetime.utcnow() + timedelta(seconds=expires_in - 60)
    )
    db.session.commit()

    session["user_id"] = user.id
    return redirect(url_for("main.dashboard"))


@auth_bp.route("/logout")
def logout():
    session.clear()
    logout_url = (
        f"{current_app.config['AUTHORITY']}/oauth2/v2.0/logout"
        f"?post_logout_redirect_uri={url_for('main.index', _external=True)}"
    )
    return redirect(logout_url)


# ── Main Routes ───────────────────────────────────────────────────────────────

@main_bp.route("/")
def index():
    user = _current_user()
    if user:
        return redirect(url_for("main.dashboard"))
    return render_template("login.html")


@main_bp.route("/dashboard")
@_require_login
def dashboard():
    user = _current_user()
    _refresh_token_if_needed(user)

    tasks = (
        Task.query
        .filter_by(user_id=user.id)
        .order_by(Task.created_at.desc())
        .all()
    )
    return render_template("dashboard.html", user=user, tasks=tasks)


@main_bp.route("/fetch-emails", methods=["POST"])
@_require_login
def fetch_emails():
    """Poll Outlook for new unread emails and run them through the AI pipeline."""
    user = _current_user()
    _refresh_token_if_needed(user)

    try:
        emails = outlook_service.fetch_latest_emails(user.access_token, count=5)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500

    created = 0
    for email in emails:
        task = scheduler_service.process_new_email(user, email)
        if task:
            created += 1

    return jsonify({"fetched": len(emails), "tasks_created": created})


@main_bp.route("/tasks/<int:task_id>/approve", methods=["POST"])
@_require_login
def approve_task(task_id):
    """Approve a task and schedule it. Accepts JSON body with optional start_time."""
    user = _current_user()
    task = Task.query.filter_by(id=task_id, user_id=user.id).first_or_404()

    if task.status not in ("Pending",):
        return jsonify({"error": "Task is not in Pending status."}), 400

    data = request.get_json(silent=True) or {}
    # Default: 1 hour from now
    preferred_start_str = data.get("start_time")
    if preferred_start_str:
        try:
            preferred_start = datetime.fromisoformat(preferred_start_str)
        except ValueError:
            return jsonify({"error": "Invalid start_time format. Use ISO 8601."}), 400
    else:
        preferred_start = datetime.utcnow() + timedelta(hours=1)

    duration = int(data.get("duration_minutes", 30))

    _refresh_token_if_needed(user)
    try:
        cal_event = scheduler_service.approve_and_schedule(
            user, task, preferred_start, duration
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500

    return jsonify({
        "status": "Scheduled",
        "event_id": cal_event.outlook_event_id,
        "start": cal_event.start_time.isoformat(),
        "rescheduled": cal_event.rescheduled,
    })


@main_bp.route("/tasks/<int:task_id>/complete", methods=["POST"])
@_require_login
def complete_task(task_id):
    """Mark a task as complete and notify the original sender."""
    user = _current_user()
    task = Task.query.filter_by(id=task_id, user_id=user.id).first_or_404()

    if task.status not in ("Scheduled", "Approved"):
        return jsonify({"error": "Task must be Scheduled before completing."}), 400

    _refresh_token_if_needed(user)
    scheduler_service.complete_task(user, task)
    return jsonify({"status": "Completed"})


@main_bp.route("/tasks/<int:task_id>/reject", methods=["POST"])
@_require_login
def reject_task(task_id):
    user = _current_user()
    task = Task.query.filter_by(id=task_id, user_id=user.id).first_or_404()
    scheduler_service.reject_task(task)
    return jsonify({"status": "Rejected"})


@main_bp.route("/tasks/<int:task_id>", methods=["GET"])
@_require_login
def task_detail(task_id):
    user = _current_user()
    task = Task.query.filter_by(id=task_id, user_id=user.id).first_or_404()
    return render_template("task_detail.html", task=task)
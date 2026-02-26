from datetime import datetime
from app import db


class User(db.Model):
    """Represents an authenticated Microsoft 365 user."""
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    ms_user_id = db.Column(db.String(100), unique=True, nullable=False)   # Azure object ID
    display_name = db.Column(db.String(150))
    email = db.Column(db.String(200), unique=True, nullable=False)
    access_token = db.Column(db.Text)      # Short-lived MS Graph token
    refresh_token = db.Column(db.Text)     # Used to obtain new access tokens
    token_expires_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    tasks = db.relationship("Task", back_populates="user", lazy="dynamic")
    calendar_events = db.relationship("CalendarEvent", back_populates="user", lazy="dynamic")

    def __repr__(self):
        return f"<User {self.email}>"


class Task(db.Model):
    """An AI-extracted task derived from an incoming email."""
    __tablename__ = "tasks"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)

    # Email metadata
    email_id = db.Column(db.String(200))          # Outlook message ID (for dedup)
    sender_email = db.Column(db.String(200))
    sender_name = db.Column(db.String(150))
    email_subject = db.Column(db.String(500))

    # AI-generated content
    summary = db.Column(db.Text)
    action_item = db.Column(db.Text)
    priority = db.Column(db.String(20), default="Medium")  # High / Medium / Low

    # Workflow
    status = db.Column(db.String(30), default="Pending")
    # Pending → Approved → Scheduled → Completed / Rejected
    assigned_to = db.Column(db.String(200))

    # Scheduling
    scheduled_start = db.Column(db.DateTime)
    scheduled_end = db.Column(db.DateTime)
    duration_minutes = db.Column(db.Integer, default=30)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    user = db.relationship("User", back_populates="tasks")
    calendar_event = db.relationship("CalendarEvent", back_populates="task", uselist=False)

    def __repr__(self):
        return f"<Task {self.id} [{self.status}] {self.action_item[:40]}>"


class CalendarEvent(db.Model):
    """An Outlook Calendar event linked to an approved Task."""
    __tablename__ = "calendar_events"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    task_id = db.Column(db.Integer, db.ForeignKey("tasks.id"), unique=True, nullable=False)

    outlook_event_id = db.Column(db.String(300))  # ID returned by Graph API
    subject = db.Column(db.String(500))
    start_time = db.Column(db.DateTime)
    end_time = db.Column(db.DateTime)
    is_conflict = db.Column(db.Boolean, default=False)
    rescheduled = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    user = db.relationship("User", back_populates="calendar_events")
    task = db.relationship("Task", back_populates="calendar_event")

    def __repr__(self):
        return f"<CalendarEvent {self.outlook_event_id} {self.start_time}>"
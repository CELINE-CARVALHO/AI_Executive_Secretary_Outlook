"""
scheduler_service.py
────────────────────
Orchestrates the full lifecycle of a task:
  1. Process raw email → AI analysis → save Task
  2. Approve task → create Calendar event (with conflict detection)
  3. Complete task → send notification
"""

import logging
from datetime import datetime, timedelta

from app import db
from app.models import Task, CalendarEvent, User
from app.services import groq_service, outlook_service

logger = logging.getLogger(__name__)


def process_new_email(user: User, email: dict) -> Task | None:
    """
    Run the full email → AI → Task pipeline for a single email dict.

    Steps:
      1. Check we haven't already processed this email (by email_id)
      2. Call Groq to analyse the email body
      3. Persist a new Task in SQLite
    """
    # Deduplication guard
    existing = Task.query.filter_by(
        user_id=user.id, email_id=email["id"]
    ).first()
    if existing:
        logger.info("Email %s already processed — skipping.", email["id"])
        return None

    try:
        analysis = groq_service.analyze_email(email["body"])
    except ValueError as exc:
        logger.error("Groq analysis failed for email %s: %s", email["id"], exc)
        return None

    task = Task(
        user_id=user.id,
        email_id=email["id"],
        sender_email=email["sender_email"],
        sender_name=email["sender_name"],
        email_subject=email["subject"],
        summary=analysis["summary"],
        action_item=analysis["action_item"],
        priority=analysis["priority"],
        status="Pending",
    )
    db.session.add(task)
    db.session.commit()

    # Mark email as read so we don't process it again on the next poll
    try:
        outlook_service.mark_email_as_read(user.access_token, email["id"])
    except Exception as exc:
        logger.warning("Could not mark email as read: %s", exc)

    logger.info("Task %d created from email %s", task.id, email["id"])
    return task


def approve_and_schedule(user: User, task: Task,
                          preferred_start: datetime,
                          duration_minutes: int = 30) -> CalendarEvent:
    """
    Approve a pending Task and create an Outlook Calendar event.

    Conflict detection:
      - Queries /me/calendarView for the preferred slot.
      - If busy → finds the next free 30-minute working-hours slot.
    """
    task.status = "Approved"
    task.duration_minutes = duration_minutes

    # Conflict check & rescheduling
    slot_start, slot_end = outlook_service.find_next_free_slot(
        user.access_token, preferred_start, duration_minutes
    )
    rescheduled = (slot_start != preferred_start)

    outlook_event_id = outlook_service.create_calendar_event(
        access_token=user.access_token,
        subject=f"[Task] {task.action_item[:120]}",
        start=slot_start,
        end=slot_end,
        body=f"Summary: {task.summary}\n\nAction: {task.action_item}",
    )

    task.scheduled_start = slot_start
    task.scheduled_end = slot_end
    task.status = "Scheduled"

    cal_event = CalendarEvent(
        user_id=user.id,
        task_id=task.id,
        outlook_event_id=outlook_event_id,
        subject=task.action_item[:120],
        start_time=slot_start,
        end_time=slot_end,
        is_conflict=rescheduled,
        rescheduled=rescheduled,
    )
    db.session.add(cal_event)
    db.session.commit()

    if rescheduled:
        logger.info(
            "Task %d rescheduled from %s → %s due to conflict.",
            task.id, preferred_start, slot_start
        )

    return cal_event


def complete_task(user: User, task: Task):
    """
    Mark a task as Completed and send a notification email to the original sender.
    """
    task.status = "Completed"
    db.session.commit()

    try:
        outlook_service.send_completion_email(
            access_token=user.access_token,
            to_email=task.sender_email,
            to_name=task.sender_name,
            task_summary=task.summary,
            action_item=task.action_item,
        )
        logger.info("Completion notification sent to %s for task %d.",
                    task.sender_email, task.id)
    except Exception as exc:
        logger.error("Failed to send completion email for task %d: %s", task.id, exc)


def reject_task(task: Task):
    """Mark a task as Rejected (no calendar event created)."""
    task.status = "Rejected"
    db.session.commit()
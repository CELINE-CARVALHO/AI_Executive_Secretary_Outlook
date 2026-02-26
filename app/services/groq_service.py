"""
groq_service.py
───────────────
Handles all communication with the Groq API.

Groq offers OpenAI-compatible endpoints so we call
POST https://api.groq.com/openai/v1/chat/completions
with a Bearer token (your GROQ_API_KEY).

Supported models (as of 2024):
  - llama3-8b-8192       (fast, good for most tasks)
  - llama3-70b-8192      (smarter, slower)
  - mixtral-8x7b-32768   (great for long contexts)
"""

import json
import logging
import requests
from flask import current_app

logger = logging.getLogger(__name__)


def analyze_email(email_content: str) -> dict:
    """
    Send email content to Groq LLM and receive structured JSON back.

    Returns a dict with keys:
        summary     – 2-3 sentence plain-English summary
        action_item – single concrete task the executive must do
        priority    – "High" | "Medium" | "Low"

    Raises ValueError on API / parsing errors so callers can handle gracefully.
    """
    api_key = current_app.config["GROQ_API_KEY"]
    model = current_app.config["GROQ_MODEL"]
    url = current_app.config["GROQ_API_URL"]

    if not api_key:
        raise ValueError("GROQ_API_KEY is not set in the environment.")

    # ── Prompt Engineering ────────────────────────────────────────────────────
    # We instruct the model to return ONLY a JSON object so we can parse it
    # deterministically. The instruction is in the system prompt; the email
    # content is in the user message.
    system_prompt = """You are an AI executive secretary assistant.
Your job is to analyse incoming business emails and extract key information.

RULES:
1. Respond ONLY with a valid JSON object — no markdown, no extra text.
2. Keep the summary concise (2-3 sentences maximum).
3. Action item must be a single, actionable task.
4. Priority must be exactly one of: High, Medium, Low.

JSON schema:
{
  "summary": "<2-3 sentence overview of the email>",
  "action_item": "<one clear task the recipient must perform>",
  "priority": "High|Medium|Low"
}"""

    user_message = f"Analyse this email:\n\n{email_content[:4000]}"  # guard context window

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user",   "content": user_message},
        ],
        "temperature": 0.2,   # Low temperature → more deterministic / consistent JSON
        "max_tokens": 400,
    }

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    # ── API Call ──────────────────────────────────────────────────────────────
    try:
        response = requests.post(url, headers=headers, json=payload, timeout=30)
        response.raise_for_status()
    except requests.exceptions.Timeout:
        logger.error("Groq API request timed out.")
        raise ValueError("Groq API timed out. Please try again.")
    except requests.exceptions.HTTPError as e:
        logger.error("Groq API HTTP error: %s — %s", e, response.text)
        raise ValueError(f"Groq API returned an error: {response.status_code}")
    except requests.exceptions.RequestException as e:
        logger.error("Groq API connection error: %s", e)
        raise ValueError("Could not connect to Groq API.")

    # ── Parse Response ────────────────────────────────────────────────────────
    raw_text = response.json()["choices"][0]["message"]["content"].strip()

    # Strip accidental markdown fences the model might add
    if raw_text.startswith("```"):
        raw_text = raw_text.split("```")[1]
        if raw_text.startswith("json"):
            raw_text = raw_text[4:]

    try:
        result = json.loads(raw_text)
    except json.JSONDecodeError:
        logger.error("Groq returned non-JSON: %s", raw_text)
        raise ValueError("AI returned an invalid response. Please retry.")

    # ── Validate & Sanitise ───────────────────────────────────────────────────
    allowed_priorities = {"High", "Medium", "Low"}
    if result.get("priority") not in allowed_priorities:
        result["priority"] = "Medium"

    result.setdefault("summary", "No summary available.")
    result.setdefault("action_item", "Review email manually.")

    return result
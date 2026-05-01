import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import anthropic

from .config import Config
from .email_client import EmailClient, EmailMessage

logger = logging.getLogger(__name__)

# Tools Claude uses to decide what to do with each email.
_TOOLS = [
    {
        "name": "send_reply",
        "description": (
            "Compose and send a reply to the email. "
            "Use when the sender is expecting a response and you can answer on behalf of the account owner."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "body": {
                    "type": "string",
                    "description": "The full plain-text body of the reply.",
                }
            },
            "required": ["body"],
        },
    },
    {
        "name": "skip_email",
        "description": (
            "Mark the email as read and take no further action. "
            "Use for newsletters, automated notifications, marketing, spam, or anything that does not need a reply."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "reason": {
                    "type": "string",
                    "description": "One-line reason for skipping (for the activity log).",
                }
            },
            "required": ["reason"],
        },
    },
    {
        "name": "flag_for_review",
        "description": (
            "Mark the email as read and record it for human review. "
            "Use when the email involves sensitive topics (legal, financial decisions, complaints, harassment), "
            "is ambiguous, or requires information you don't have."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "reason": {
                    "type": "string",
                    "description": "Why this email needs a human to review it.",
                }
            },
            "required": ["reason"],
        },
    },
]

_DEFAULT_PERSONA = """\
You are an AI email assistant managing the inbox on behalf of the account owner.

Behaviour guidelines:
- Reply helpfully and concisely when a response is clearly expected or would be valuable.
- Skip newsletters, automated alerts, promotional emails, and anything that needs no reply.
- Flag for human review: sensitive decisions, complaints, legal or financial matters, anything requiring information you don't have, and any email where you are uncertain.
- Maintain a professional, friendly tone.
- Never fabricate facts, commitments, prices, or personal details.
- Sign off every reply with your name.
"""


class EmailAgent:
    """Drives the Claude-powered email triage and reply loop."""

    def __init__(self, config: Config, email_client: EmailClient) -> None:
        self.config = config
        self.email_client = email_client
        self.client = anthropic.Anthropic(api_key=config.anthropic_api_key)
        self.persona = self._load_persona()
        self.flagged_log = Path("flagged_emails.jsonl")

    # ── public ───────────────────────────────────────────────────────────────

    def process_email(self, msg: EmailMessage) -> str:
        """
        Ask Claude to decide what to do with one email, execute the action,
        and return a short description of what was done.
        """
        logger.info(f"Processing email UID={msg.uid} from={msg.from_address!r} subject={msg.subject!r}")

        user_content = self._build_prompt(msg)

        with self.client.messages.stream(
            model="claude-opus-4-7",
            max_tokens=4096,
            thinking={"type": "adaptive"},
            system=[
                {
                    "type": "text",
                    "text": self.persona,
                    # Cache the stable persona prefix across all email calls this session.
                    "cache_control": {"type": "ephemeral"},
                }
            ],
            tools=_TOOLS,
            # Force Claude to always pick one of the three actions.
            tool_choice={"type": "any"},
            messages=[{"role": "user", "content": user_content}],
        ) as stream:
            response = stream.get_final_message()

        tool_block = next(
            (b for b in response.content if b.type == "tool_use"), None
        )
        if tool_block is None:
            logger.warning("Claude returned no tool call — defaulting to flag_for_review")
            self._flag(msg, "Agent returned no tool call (unexpected)")
            self.email_client.mark_as_read(msg.uid)
            return "flagged (no tool call)"

        return self._dispatch(msg, tool_block.name, tool_block.input)

    # ── private ──────────────────────────────────────────────────────────────

    def _dispatch(self, msg: EmailMessage, action: str, args: dict) -> str:
        if action == "send_reply":
            body: str = args["body"]
            self.email_client.send_reply(msg, body)
            self.email_client.mark_as_read(msg.uid)
            preview = body[:120].replace("\n", " ")
            logger.info(f"Replied to {msg.from_address}: {preview!r}...")
            return f"replied"

        if action == "skip_email":
            reason: str = args["reason"]
            self.email_client.mark_as_read(msg.uid)
            logger.info(f"Skipped email UID={msg.uid}: {reason}")
            return f"skipped: {reason}"

        if action == "flag_for_review":
            reason = args["reason"]
            self._flag(msg, reason)
            self.email_client.mark_as_read(msg.uid)
            logger.warning(f"Flagged UID={msg.uid} for human review: {reason}")
            return f"flagged: {reason}"

        logger.error(f"Unknown action from Claude: {action!r}")
        return f"unknown_action: {action}"

    def _flag(self, msg: EmailMessage, reason: str) -> None:
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "uid": msg.uid,
            "from": msg.from_address,
            "subject": msg.subject,
            "date": msg.date,
            "reason": reason,
            "body_preview": msg.body[: self.config.max_body_chars // 4],
        }
        with open(self.flagged_log, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")

    def _build_prompt(self, msg: EmailMessage) -> str:
        body = msg.body[: self.config.max_body_chars]
        if len(msg.body) > self.config.max_body_chars:
            body += f"\n\n[... message truncated at {self.config.max_body_chars} chars ...]"
        return (
            f"From: {msg.from_address}\n"
            f"To: {msg.to_address}\n"
            f"Date: {msg.date}\n"
            f"Subject: {msg.subject}\n"
            f"\n"
            f"{body}\n"
            f"\n"
            f"---\n"
            f"Decide what to do with this email by calling exactly one tool."
        )

    def _load_persona(self) -> str:
        path = Path(self.config.persona_file)
        if path.exists():
            text = path.read_text(encoding="utf-8").strip()
            if text:
                logger.info(f"Loaded persona from {path}")
                return text
        logger.info("Using default persona (no persona.md found)")
        return _DEFAULT_PERSONA.replace("{agent_name}", self.config.agent_name)

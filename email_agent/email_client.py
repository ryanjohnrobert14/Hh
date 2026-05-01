import imaplib
import smtplib
import email
import logging
from email.header import decode_header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class EmailMessage:
    uid: str
    message_id: str
    from_address: str
    to_address: str
    subject: str
    body: str
    date: str
    reply_to: Optional[str] = field(default=None)
    in_reply_to: Optional[str] = field(default=None)
    references: Optional[str] = field(default=None)


class EmailClient:
    def __init__(self, config):
        self.config = config

    def fetch_unread(self) -> list[EmailMessage]:
        """Fetch unread emails via IMAP UID search."""
        messages = []
        with imaplib.IMAP4_SSL(self.config.imap_host, self.config.imap_port) as imap:
            imap.login(self.config.email_address, self.config.email_password)
            imap.select("INBOX")
            _, data = imap.uid("search", None, "UNSEEN")
            uid_list = data[0].split()
            logger.debug(f"Found {len(uid_list)} unread UIDs")
            for uid in uid_list:
                try:
                    _, raw_data = imap.uid("fetch", uid, "(RFC822)")
                    if raw_data and raw_data[0]:
                        raw = raw_data[0][1]
                        msg = email.message_from_bytes(raw)
                        parsed = self._parse(uid.decode(), msg)
                        if parsed:
                            messages.append(parsed)
                except Exception as exc:
                    logger.error(f"Error fetching UID {uid}: {exc}")
        return messages

    def mark_as_read(self, uid: str) -> None:
        with imaplib.IMAP4_SSL(self.config.imap_host, self.config.imap_port) as imap:
            imap.login(self.config.email_address, self.config.email_password)
            imap.select("INBOX")
            imap.uid("store", uid.encode(), "+FLAGS", "\\Seen")

    def send_reply(self, original: EmailMessage, reply_body: str) -> None:
        reply_subject = (
            original.subject
            if original.subject.lower().startswith("re:")
            else f"Re: {original.subject}"
        )
        to_addr = original.reply_to or original.from_address

        msg = MIMEMultipart("alternative")
        msg["From"] = self.config.email_address
        msg["To"] = to_addr
        msg["Subject"] = reply_subject
        msg["In-Reply-To"] = original.message_id
        msg["References"] = (
            f"{original.references} {original.message_id}".strip()
            if original.references
            else original.message_id
        )
        msg.attach(MIMEText(reply_body, "plain", "utf-8"))

        with smtplib.SMTP(self.config.smtp_host, self.config.smtp_port) as smtp:
            smtp.ehlo()
            smtp.starttls()
            smtp.login(self.config.email_address, self.config.email_password)
            smtp.send_message(msg)

        logger.info(f"Reply sent → {to_addr} | Subject: {reply_subject}")

    # ── helpers ──────────────────────────────────────────────────────────────

    def _parse(self, uid: str, msg) -> Optional[EmailMessage]:
        subject = self._decode_str(msg.get("Subject", "(no subject)"))
        from_addr = self._decode_str(msg.get("From", ""))
        to_addr = self._decode_str(msg.get("To", ""))
        date = msg.get("Date", "")
        message_id = msg.get("Message-ID", f"<generated-{uid}>")
        reply_to = msg.get("Reply-To")
        in_reply_to = msg.get("In-Reply-To")
        references = msg.get("References")
        body = self._extract_body(msg)
        if not from_addr:
            return None
        return EmailMessage(
            uid=uid,
            message_id=message_id,
            from_address=from_addr,
            to_address=to_addr,
            subject=subject,
            body=body,
            date=date,
            reply_to=reply_to,
            in_reply_to=in_reply_to,
            references=references,
        )

    def _decode_str(self, value: str) -> str:
        parts = decode_header(value or "")
        decoded = []
        for part, charset in parts:
            if isinstance(part, bytes):
                decoded.append(part.decode(charset or "utf-8", errors="replace"))
            else:
                decoded.append(str(part))
        return " ".join(decoded).strip()

    def _extract_body(self, msg) -> str:
        if msg.is_multipart():
            for part in msg.walk():
                if (
                    part.get_content_type() == "text/plain"
                    and "attachment" not in str(part.get("Content-Disposition", ""))
                ):
                    try:
                        charset = part.get_content_charset() or "utf-8"
                        return part.get_payload(decode=True).decode(charset, errors="replace").strip()
                    except Exception:
                        continue
        else:
            try:
                charset = msg.get_content_charset() or "utf-8"
                return msg.get_payload(decode=True).decode(charset, errors="replace").strip()
            except Exception:
                pass
        return ""

import os
from dataclasses import dataclass

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


@dataclass
class Config:
    imap_host: str
    imap_port: int
    smtp_host: str
    smtp_port: int
    email_address: str
    email_password: str
    anthropic_api_key: str
    agent_name: str
    poll_interval_seconds: int
    persona_file: str
    max_body_chars: int

    @classmethod
    def from_env(cls) -> "Config":
        required = ["IMAP_HOST", "SMTP_HOST", "EMAIL_ADDRESS", "EMAIL_PASSWORD", "ANTHROPIC_API_KEY"]
        missing = [k for k in required if not os.environ.get(k)]
        if missing:
            raise ValueError(f"Missing required environment variables: {', '.join(missing)}")

        return cls(
            imap_host=os.environ["IMAP_HOST"],
            imap_port=int(os.getenv("IMAP_PORT", "993")),
            smtp_host=os.environ["SMTP_HOST"],
            smtp_port=int(os.getenv("SMTP_PORT", "587")),
            email_address=os.environ["EMAIL_ADDRESS"],
            email_password=os.environ["EMAIL_PASSWORD"],
            anthropic_api_key=os.environ["ANTHROPIC_API_KEY"],
            agent_name=os.getenv("AGENT_NAME", "Email Assistant"),
            poll_interval_seconds=int(os.getenv("POLL_INTERVAL_SECONDS", "60")),
            persona_file=os.getenv("PERSONA_FILE", "persona.md"),
            max_body_chars=int(os.getenv("MAX_BODY_CHARS", "8000")),
        )

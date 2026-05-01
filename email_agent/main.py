"""
Email Monitoring Agent — entry point.

Usage:
    python -m email_agent          # run the monitoring loop
    python -m email_agent --once   # process pending emails once and exit
"""

import argparse
import logging
import sys
import time

from .agent import EmailAgent
from .config import Config
from .email_client import EmailClient

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
logger = logging.getLogger(__name__)


def process_once(agent: EmailAgent, email_client: EmailClient) -> int:
    """Fetch and process all unread emails. Returns number processed."""
    emails = email_client.fetch_unread()
    if not emails:
        logger.info("No unread emails.")
        return 0

    logger.info(f"Processing {len(emails)} unread email(s)...")
    processed = 0
    for msg in emails:
        try:
            action = agent.process_email(msg)
            logger.info(f"[{action}] from={msg.from_address!r} subject={msg.subject!r}")
            processed += 1
        except Exception as exc:
            logger.error(f"Failed to process UID={msg.uid}: {exc}", exc_info=True)

    return processed


def run_loop(agent: EmailAgent, email_client: EmailClient, interval: int) -> None:
    logger.info(f"Monitoring {email_client.config.email_address} — polling every {interval}s")
    while True:
        try:
            process_once(agent, email_client)
        except KeyboardInterrupt:
            logger.info("Interrupted — shutting down.")
            sys.exit(0)
        except Exception as exc:
            logger.error(f"Unexpected error in poll cycle: {exc}", exc_info=True)
        time.sleep(interval)


def main() -> None:
    parser = argparse.ArgumentParser(description="AI email monitoring agent")
    parser.add_argument(
        "--once",
        action="store_true",
        help="Process pending emails once and exit (no polling loop)",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity (default: INFO)",
    )
    args = parser.parse_args()

    logging.getLogger().setLevel(args.log_level)

    try:
        config = Config.from_env()
    except ValueError as exc:
        logger.error(str(exc))
        sys.exit(1)

    email_client = EmailClient(config)
    agent = EmailAgent(config, email_client)

    if args.once:
        count = process_once(agent, email_client)
        logger.info(f"Done — processed {count} email(s).")
    else:
        run_loop(agent, email_client, config.poll_interval_seconds)


if __name__ == "__main__":
    main()

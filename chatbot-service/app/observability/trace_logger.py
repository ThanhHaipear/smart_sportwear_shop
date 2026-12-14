import logging
import sys
import hashlib
from typing import Any
from app.observability.http_middleware import current_correlation_id


def setup_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter(
            fmt="%(asctime)s [%(levelname)-8s] %(name)s — %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S",
        )
    )
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))
    root.handlers.clear()
    root.addHandler(handler)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)


def session_reference(session_id: str) -> str:
    return hashlib.sha256(str(session_id).encode('utf-8')).hexdigest()[:12]


def log_chat_request(
    logger: logging.Logger,
    session_id: str,
    user_id: str | None,
    channel: str,
    message: str,
) -> None:
    logger.info(
        f"[{session_reference(session_id)}] chat_request | "
        f"authenticated={user_id is not None} channel={channel if channel in {'web','mobile','api','benchmark'} else 'other'} len={len(message)}"
    )


def log_tool_call(
    logger: logging.Logger,
    session_id: str,
    tool_name: str,
    args: dict[str, Any],
) -> None:
    logger.debug(f"[{session_reference(session_id)}] tool_call | tool={tool_name} argument_count={len(args)}")


def log_pending_event(
    logger: logging.Logger,
    session_id: str,
    event: str,
    tool: str,
    display: str = "",
) -> None:
    logger.info(
        f"[{session_reference(session_id)}] pending_action | event={event} tool={tool} has_display={bool(display)}"
    )

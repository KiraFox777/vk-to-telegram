"""Classify Telegram Bot API responses without guessing about ambiguous outcomes."""

from dataclasses import dataclass
import json
from typing import Any, Optional


@dataclass(frozen=True)
class TelegramOutcome:
    status: str  # SENT, FAILED, or UNKNOWN
    message_ids: tuple[int, ...] = ()
    error_code: Optional[int] = None
    retry_after: Optional[int] = None
    description: Optional[str] = None


def classify_telegram_response(http_status: Optional[int], body: Any) -> TelegramOutcome:
    """Classify a parsed JSON body or raw response text.

    SENT requires Telegram's explicit ok=true and message identifier(s).
    An explicit Telegram ok=false is a known rejection. Invalid/missing JSON
    or an incomplete success response is UNKNOWN.
    """
    if isinstance(body, (str, bytes, bytearray)):
        try:
            body = json.loads(body)
        except (TypeError, ValueError, UnicodeDecodeError):
            return TelegramOutcome("UNKNOWN", description="response is not valid JSON")

    if not isinstance(body, dict) or not isinstance(body.get("ok"), bool):
        return TelegramOutcome("UNKNOWN", description="missing Telegram ok flag")

    if body["ok"] is False:
        error_code = body.get("error_code")
        parameters = body.get("parameters")
        retry_after = parameters.get("retry_after") if isinstance(parameters, dict) else None
        description = body.get("description")
        return TelegramOutcome(
            "FAILED",
            error_code=error_code if isinstance(error_code, int) else None,
            retry_after=retry_after if isinstance(retry_after, int) else None,
            description=description if isinstance(description, str) else None,
        )

    result = body.get("result")
    if isinstance(result, dict):
        message_id = result.get("message_id")
        if isinstance(message_id, int):
            return TelegramOutcome("SENT", message_ids=(message_id,))

    if isinstance(result, list) and result:
        message_ids = tuple(
            item.get("message_id")
            for item in result
            if isinstance(item, dict) and isinstance(item.get("message_id"), int)
        )
        if len(message_ids) == len(result):
            return TelegramOutcome("SENT", message_ids=message_ids)

    return TelegramOutcome("UNKNOWN", description="ok=true but result/message_id is incomplete")

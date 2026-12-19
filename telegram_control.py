"""Edit the single Telegram action card; never change delivery or draft state."""
import requests
from threading import RLock


def message_id_from_response(response):
    try:
        body = response.json()
        value = body.get("result", {}).get("message_id") if body.get("ok") is True else None
        return value if isinstance(value, int) and not isinstance(value, bool) else None
    except (ValueError, AttributeError, TypeError):
        return None


def show_control(token, chat_id, draft, text, keyboard, send_message):
    control = draft.get("_telegram_control")
    if not control or not control.get("message_id"):
        return send_message(token, chat_id, text, keyboard)
    payload = {
        "chat_id": chat_id,
        "message_id": control["message_id"],
        "text": text,
        "reply_markup": {"inline_keyboard": keyboard or []},
    }
    response = requests.post(
        f"https://api.telegram.org/bot{token}/editMessageText",
        json=payload, timeout=30,
    )
    # Only a definitive missing/unalterable message permits creating a new one.
    # An ambiguous error must not trigger a duplicate screen.
    if response.status_code == 400:
        try:
            body = response.json()
            detail = str(body.get("description", "")).lower()
        except (ValueError, AttributeError, TypeError):
            detail = ""
        if "message to edit not found" in detail or "message can't be edited" in detail:
            response = send_message(token, chat_id, text, keyboard)
            new_id = message_id_from_response(response)
            if new_id is not None:
                control["message_id"] = new_id
    return response


def return_to_main(token, chat_id, draft, send_message):
    control = draft.get("_telegram_control")
    if not control:
        return None
    return show_control(token, chat_id, draft, control["text"], control["keyboard"], send_message)


def complete_destination(token, chat_id, draft, text, prefix, send_message):
    control = draft.get("_telegram_control")
    if not control:
        return send_message(token, chat_id, text)
    lock = control.setdefault("_lock", RLock())
    with lock:
        control["keyboard"] = [
            kept for row in control["keyboard"]
            if (kept := [b for b in row if not b["callback_data"].startswith(prefix)])
        ]
        notices = control.setdefault("notices", {})
        notices[prefix] = text
        control["text"] = "\n\n".join(notices.values())
        return show_control(token, chat_id, draft, control["text"], control["keyboard"], send_message)

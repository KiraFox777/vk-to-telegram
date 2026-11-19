from flask import Flask, request, jsonify

from avito_queue import enqueue, claim, complete, fail, get_job, begin_send, release_send

import requests
import time
import os
import json
import re
import html
from urllib.parse import urljoin, urlparse

from youla_parser import parse_youla, format_youla_text
from address_utils import normalize_street_name
from vk_workflow import send_prepare_message, is_vk_callback, handle_vk_callback, handle_vk_message
from vk_database import send_database_prepare_message, is_vkdb_callback, handle_vkdb_callback, handle_vkdb_message


app = Flask(__name__)

WORKER_SECRET = os.getenv("LOCAL_SERVER_SECRET", "").strip()
WORKER_VK_ACTIONS_ENABLED = os.getenv(
    "WORKER_VK_ACTIONS_ENABLED", "true"
).strip().lower() in {"1", "true", "yes", "on"}

TG_BOT_TOKEN = os.getenv("TG_BOT_TOKEN")
TG_CHANNEL_ID = os.getenv("TG_CHANNEL_ID")
PINNED_MESSAGE_ID = os.getenv("PINNED_MESSAGE_ID")

VK_CONFIRMATION_TOKEN = os.getenv("VK_CONFIRMATION_TOKEN")
VK_SECRET = os.getenv("VK_SECRET")


# ============================================================
# Защита от дублей
# ============================================================

PROCESSED_POSTS = set()
# Media requests with a lost/ambiguous response must not be sent again when
# VK retries the callback during this process lifetime.
UNCERTAIN_POSTS = set()


# ============================================================
# Контакты
# ============================================================

FOOTER = """
📞 <b>Контакты:</b>

VK: https://vk.com/id89740500

Телефон: 89631004508
"""


# ============================================================
# НОРМАЛИЗАЦИЯ НАЗВАНИЙ УЛИЦ
# ============================================================

def normalize_street_data(obj):
    """
    Рекурсивно проходит структуру Youla
    и нормализует строки адреса.
    """

    if isinstance(obj, dict):
        result = {}

        for key, value in obj.items():

            if isinstance(value, str):

                key_lower = str(key).lower()

                address_keys = (
                    "address",
                    "street",
                    "улица",
                    "адрес",
                    "location",
                    "location_name",
                    "street_name",
                    "formatted_address",
                )

                if any(
                    item in key_lower
                    for item in address_keys
                ):
                    result[key] = normalize_street_name(value)
                else:
                    result[key] = value

            else:
                result[key] = normalize_street_data(value)

        return result

    if isinstance(obj, list):
        return [
            normalize_street_data(item)
            for item in obj
        ]

    return obj


# ============================================================
# Очистка текста VK
# ============================================================

def clean_text(text):

    if not text:
        return ""

    # Удаляем конструкции вида [id123|Имя]
    text = re.sub(
        r"\[id\d+\|.*?\]",
        "",
        text
    )

    # Удаляем @id123
    text = re.sub(
        r"@id\d+",
        "",
        text
    )

    # Удаляем ссылки VK
    text = re.sub(
        r"https?://vk\.com/\S+",
        "",
        text
    )

    # Убираем лишние пробелы
    text = re.sub(
        r"\s+",
        " ",
        text
    ).strip()

    return text


# ============================================================
# Раскрытие редиректной ссылки
# ============================================================

def _is_cian_host(url):
    try:
        parsed = urlparse(str(url or ""))
        host = (parsed.hostname or "").lower().rstrip(".")
        return (
            parsed.scheme.lower() in ("http", "https")
            and not parsed.username
            and not parsed.password
            and (host == "cian.ru" or host.endswith(".cian.ru"))
        )
    except Exception:
        return False


def _is_avito_host(url):
    try:
        parsed = urlparse(str(url or ""))
        host = (parsed.hostname or "").lower().rstrip(".")
        return (
            parsed.scheme.lower() in ("http", "https")
            and not parsed.username
            and not parsed.password
            and (host == "avito.ru" or host.endswith(".avito.ru"))
        )
    except Exception:
        return False


def _is_youla_host(url):
    try:
        parsed = urlparse(str(url or ""))
        host = (parsed.hostname or "").lower().rstrip(".")
        return (
            parsed.scheme.lower() in ("http", "https")
            and not parsed.username
            and not parsed.password
            and (host == "youla.ru" or host.endswith(".youla.ru"))
        )
    except Exception:
        return False


def _is_supported_worker_url(url):
    parsed = urlparse(str(url or "").strip())
    return (
        parsed.scheme.lower() == "https"
        and not parsed.username
        and not parsed.password
        and (_is_cian_host(url) or _is_avito_host(url))
    )


def _normalize_cian_url(url):
    parsed = urlparse(str(url or "").strip())
    if _is_cian_host(url):
        return parsed._replace(scheme="https").geturl()
    return str(url or "").strip()


def _normalize_avito_url(url):
    parsed = urlparse(str(url or "").strip())
    if _is_avito_host(url):
        return parsed._replace(scheme="https").geturl()
    return str(url or "").strip()


def _normalize_youla_url(url):
    parsed = urlparse(str(url or "").strip())
    if _is_youla_host(url):
        return parsed._replace(scheme="https").geturl()
    return str(url or "").strip()


def extract_listing_url(message):
    """Return the first visible URL, or the target of a Telegram text link."""
    if not isinstance(message, dict):
        return None

    for text in (message.get("text"), message.get("caption")):
        if not isinstance(text, str):
            continue
        match = re.search(r"https?://[^\s]+", text, re.IGNORECASE)
        if match:
            return match.group(0).rstrip(".,!?)]}>")

    for entities_key in ("entities", "caption_entities"):
        entities = message.get(entities_key) or []
        for entity in entities:
            if not isinstance(entity, dict) or entity.get("type") != "text_link":
                continue
            url = str(entity.get("url") or "").strip()
            if url.lower().startswith(("http://", "https://")):
                return url.rstrip(".,!?)]}>")

    return None


def _telegram_send_succeeded(response):
    try:
        payload = response.json()
    except ValueError:
        payload = {}
    return (
        response.ok
        and isinstance(payload, dict)
        and payload.get("ok") is True
    )


def _telegram_delivery_state(response):
    """Classify a Telegram API response as True, False, or None (uncertain)."""
    try:
        payload = response.json()
    except (ValueError, AttributeError):
        return None

    if not isinstance(payload, dict):
        return None
    telegram_ok = payload.get("ok")
    if telegram_ok is False:
        return False
    if telegram_ok is True and response.ok:
        return True
    # Contradictory HTTP and JSON results do not establish whether delivery
    # happened, so do not risk sending a second copy.
    return None


def _telegram_post_state(endpoint, **kwargs):
    """Send once and classify confirmed rejection vs uncertain transport outcome."""
    try:
        response = requests.post(endpoint, **kwargs)
    except requests.exceptions.ConnectTimeout:
        app.logger.warning("Telegram request was not sent: connection was not established")
        return False, None
    except Exception as error:
        app.logger.error(
            "Telegram delivery outcome is unknown: %s",
            type(error).__name__,
        )
        return None, None

    try:
        return _telegram_delivery_state(response), response
    except Exception as error:
        app.logger.error(
            "Telegram response could not be classified: %s",
            type(error).__name__,
        )
        return None, response


def resolve_url(url):
    """Resolve redirect links, but never request an Avito or Cian listing on Render."""
    current = str(url or "").strip()
    if not current:
        return current

    # Direct listing links go straight to the local worker.
    if _is_cian_host(current):
        return _normalize_cian_url(current)
    if _is_avito_host(current):
        return _normalize_avito_url(current)
    if _is_youla_host(current):
        return _normalize_youla_url(current)

    redirect_codes = {301, 302, 303, 307, 308}
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        )
    }

    for hop in range(6):
        try:
            print("========== URL RESOLVE ==========", "HOP:", hop + 1)
            print("URL:", current)
            response = requests.get(
                current,
                allow_redirects=False,
                stream=True,
                timeout=20,
                headers=headers,
            )
            status_code = response.status_code
            location = response.headers.get("Location")
            response.close()

            if status_code in redirect_codes and location:
                next_url = urljoin(current, location)
                print("REDIRECT:", status_code, "->", next_url)
                if _is_cian_host(next_url):
                    resolved = _normalize_cian_url(next_url)
                    print("CIAN TARGET: handing off without requesting listing")
                    return resolved
                if _is_avito_host(next_url):
                    resolved = _normalize_avito_url(next_url)
                    print("AVITO TARGET: handing off without requesting listing")
                    return resolved
                if _is_youla_host(next_url):
                    resolved = _normalize_youla_url(next_url)
                    print("YOULA TARGET: handing off without requesting listing")
                    return resolved
                current = next_url
                continue

            print("RESOLVED URL:", current)
            return current

        except Exception as exc:
            print("URL RESOLVE ERROR:", repr(exc))
            return current

    print("URL RESOLVE: redirect limit reached; using:", current)
    return current


# ============================================================
# Рекурсивно собираем все строки из JSON
# ============================================================

def find_all_strings(obj):

    result = []

    if isinstance(obj, dict):

        for value in obj.values():
            result.extend(
                find_all_strings(value)
            )

    elif isinstance(obj, list):

        for value in obj:
            result.extend(
                find_all_strings(value)
            )

    elif isinstance(obj, str):

        result.append(obj)

    return result


# ============================================================
# Поиск телефона внутри данных Youla
# ============================================================

def find_phone_number(obj):

    strings = find_all_strings(obj)

    phone_pattern = re.compile(
        r"(?<!\d)"
        r"(?:"
        r"\+?7[\s\-\(\)]*\d{3}[\s\-\(\)]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}"
        r"|"
        r"8[\s\-\(\)]*\d{3}[\s\-\(\)]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}"
        r")"
        r"(?!\d)"
    )

    for value in strings:

        matches = phone_pattern.findall(value)

        if not matches:
            continue

        phone = matches[0]

        digits = re.sub(
            r"\D",
            "",
            phone
        )

        if (
            digits.startswith("8")
            and len(digits) == 11
        ):
            normalized = (
                "+7"
                + digits[1:]
            )

        elif (
            digits.startswith("7")
            and len(digits) == 11
        ):
            normalized = "+" + digits

        else:
            normalized = phone

        print(
            "========== PHONE FOUND =========="
        )

        print(
            "ORIGINAL PHONE:",
            phone
        )

        print(
            "NORMALIZED PHONE:",
            normalized
        )

        print(
            "================================="
        )

        return normalized

    print(
        "========== PHONE NOT FOUND =========="
    )

    return None


# ============================================================
# Отправка поста VK в Telegram
# ============================================================

def send_to_tg(post):
    raw_text = post.get("text", "")
    text = html.escape(clean_text(raw_text)) + FOOTER
    photos = []

    for attachment in post.get("attachments", []):
        if not isinstance(attachment, dict) or attachment.get("type") != "photo":
            continue
        sizes = (attachment.get("photo") or {}).get("sizes") or []
        if sizes and isinstance(sizes[-1], dict) and sizes[-1].get("url"):
            photos.append(sizes[-1]["url"])

    print("VK PHOTOS:", len(photos))

    def send_text():
        try:
            response = requests.post(
                f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                data={
                    "chat_id": TG_CHANNEL_ID,
                    "text": text[:4096],
                    "parse_mode": "HTML",
                    "reply_to_message_id": PINNED_MESSAGE_ID,
                    "allow_sending_without_reply": True,
                },
                timeout=60,
            )
            return _telegram_delivery_state(response)
        except requests.exceptions.ConnectTimeout:
            print("VK TEXT DELIVERY NOT SENT: connection was not established")
            return False
        except Exception as error:
            print("VK TEXT DELIVERY UNCERTAIN:", type(error).__name__)
            return None

    try:
        media = []
        files = []
        selected_photos = photos[:10]

        for index, photo_url in enumerate(selected_photos, start=1):
            photo_response = None
            for attempt in range(1, 4):
                try:
                    response = requests.get(
                        photo_url,
                        timeout=(5, 10),
                        headers={"User-Agent": "Mozilla/5.0"},
                    )
                    response.raise_for_status()
                    content_type = response.headers.get("Content-Type", "").lower()
                    if not content_type.startswith("image/"):
                        raise ValueError(
                            f"URL returned non-image content: {content_type}"
                        )
                    photo_response = response
                    break
                except Exception as photo_error:
                    print(
                        f"Фото {index}, попытка {attempt}/3: {repr(photo_error)}"
                    )
                    if attempt < 3:
                        time.sleep(attempt)

            if photo_response is None:
                print(f"Фото {index}: пропускаем после 3 попыток")
                continue

            photo_index = len(files)
            file_name = f"photo{photo_index}.jpg"
            file_data = (file_name, photo_response.content, "image/jpeg")
            files.append((f"photo{photo_index}", file_data))
            item = {
                "type": "photo",
                "media": f"attach://photo{photo_index}",
            }
            if not media:
                item["caption"] = text[:1024]
                item["parse_mode"] = "HTML"
            media.append(item)

        if not media:
            delivery = send_text()
        else:
            try:
                if len(media) == 1:
                    response = requests.post(
                        f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendPhoto",
                        data={
                            "chat_id": TG_CHANNEL_ID,
                            "caption": media[0]["caption"],
                            "parse_mode": "HTML",
                            "reply_to_message_id": PINNED_MESSAGE_ID,
                            "allow_sending_without_reply": True,
                        },
                        files={"photo": files[0][1]},
                        timeout=120,
                    )
                else:
                    response = requests.post(
                        f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMediaGroup",
                        data={
                            "chat_id": TG_CHANNEL_ID,
                            "media": json.dumps(media),
                            "reply_to_message_id": PINNED_MESSAGE_ID,
                            "allow_sending_without_reply": True,
                        },
                        files=files,
                        timeout=120,
                    )
                delivery = _telegram_delivery_state(response)
            except requests.exceptions.ConnectTimeout:
                # No connection was established, so Telegram could not have
                # accepted the media request. A text fallback is safe.
                print("VK MEDIA DELIVERY NOT SENT: connection was not established")
                delivery = False
            except Exception as media_error:
                # Telegram may have accepted the upload before the response
                # was lost. Never send a text copy in this state.
                print("VK MEDIA DELIVERY UNCERTAIN:", type(media_error).__name__)
                return None

            if delivery is False:
                print("VK MEDIA DELIVERY REJECTED; trying one text fallback")
                delivery = send_text()
            elif delivery is None:
                print("VK MEDIA DELIVERY UNCERTAIN; suppressing text fallback")

        if delivery is False:
            print("VK TELEGRAM DELIVERY REJECTED")
        return delivery
    except Exception as error:
        print("VK TELEGRAM DELIVERY ERROR:", type(error).__name__)
        return False


# ============================================================
# VK Callback
# ============================================================

@app.route(
    "/",
    methods=["POST"]
)
def vk_callback():

    data = request.get_json(
        silent=True
    )

    print(
        "\n===================="
    )

    print(
        "НОВОЕ СОБЫТИЕ ОТ VK"
    )

    print(
        "===================="
    )

    callback_object = data.get("object") if isinstance(data, dict) else None
    if not isinstance(callback_object, dict):
        callback_object = {}

    callback_diagnostics = {
        "type": str(data.get("type") or "")[:40] if isinstance(data, dict) else "",
        "group_id": str(data.get("group_id") or "")[:40] if isinstance(data, dict) else "",
        "event_id": str(data.get("event_id") or "")[:80] if isinstance(data, dict) else "",
        "object_id": str(callback_object.get("id") or "")[:40],
        "post_type": str(callback_object.get("post_type") or "")[:40],
    }
    print(
        "VK CALLBACK:",
        json.dumps(callback_diagnostics, ensure_ascii=False)
    )

    print(
        "====================\n"
    )

    if not data:
        return "ok"

    # --------------------------------------------------------
    # Подтверждение Callback API
    # --------------------------------------------------------

    if data.get("type") == "confirmation":
        return VK_CONFIRMATION_TOKEN

    # --------------------------------------------------------
    # Проверка секретного ключа
    # --------------------------------------------------------

    if data.get("secret") != VK_SECRET:
        return "invalid"

    # --------------------------------------------------------
    # Обработка новых записей
    # --------------------------------------------------------

    if data.get("type") == "wall_post_new":

        post = data.get(
            "object",
            {}
        )

        print(
            "post_type =",
            post.get("post_type")
        )

        # Пропускаем предложенные записи
        if post.get("post_type") != "post":

            print(
                f"⛔ Пропускаем запись. "
                f"post_type={post.get('post_type')}"
            )

            return "ok"

        post_id = post.get(
            "id"
        )

        # Защита от дублей
        if post_id in PROCESSED_POSTS:

            print(
                f"⚠️ Дубликат записи "
                f"{post_id}, пропускаем"
            )

            return "ok"

        if post_id in UNCERTAIN_POSTS:
            app.logger.error(
                "VK post %s has an uncertain Telegram delivery result; "
                "suppressing automatic resend",
                post_id,
            )
            return "ok"

        print(
            f"✅ Передаём опубликованную "
            f"запись {post_id} в Telegram"
        )

        delivery = send_to_tg(post)
        if delivery is None:
            UNCERTAIN_POSTS.add(post_id)
            app.logger.error(
                "VK post %s has an uncertain Telegram delivery result; "
                "suppressing automatic retries",
                post_id,
            )
            return "ok"
        if delivery is False:
            app.logger.error("VK post %s was not accepted by Telegram; allowing retry", post_id)
            return "retry", 503

        PROCESSED_POSTS.add(post_id)

        return "ok"

    return "ok"


# ============================================================
# Telegram Webhook
# ============================================================

@app.route(
    "/telegram",
    methods=["POST"]
)
def telegram_webhook():

    data = request.get_json(
        silent=True
    )

    print(
        "========== TELEGRAM =========="
    )

    print(
        json.dumps(
            data,
            ensure_ascii=False,
            indent=2
        )
    )

    print(
        "=============================="
    )

    if not data:
        return jsonify({
            "ok": True
        })

    callback_query = data.get("callback_query")
    if callback_query and is_vkdb_callback(callback_query):
        handle_vkdb_callback(callback_query, TG_BOT_TOKEN)
        return jsonify({"ok": True})

    if callback_query and is_vk_callback(callback_query):
        handle_vk_callback(callback_query, TG_BOT_TOKEN)
        return jsonify({"ok": True})

    if callback_query:
        return jsonify({"ok": True})

    message = data.get(
        "message"
    )

    if message:

        chat_id = message["chat"]["id"]

        text = message.get(
            "text",
            ""
        ).strip()

        vkdb_response = handle_vkdb_message(chat_id, text, TG_BOT_TOKEN)
        if vkdb_response is not None:
            return jsonify({"ok": True})

        vk_response = handle_vk_message(chat_id, text, TG_BOT_TOKEN)
        if vk_response is not None:
            return jsonify({"ok": True})

        # ==================================================
        # /start
        # ==================================================

        if text == "/start":

            answer = (
                "Привет! Бот работает ✅"
            )

            r = requests.post(
                f"https://api.telegram.org/"
                f"bot{TG_BOT_TOKEN}/sendMessage",
                json={
                    "chat_id": chat_id,
                    "text": answer
                },
                timeout=60
            )

        else:

            # ==================================================
            # ИЩЕМ URL В СООБЩЕНИИ
            # ==================================================

            original_url = None
            resolved_url = None

            original_url = extract_listing_url(message)
            if original_url:
                resolved_url = resolve_url(original_url)

            # ==================================================
            # YOULA
            # ==================================================

            if resolved_url and _is_youla_host(resolved_url):

                print(
                    "========== YOULA =========="
                )

                print(
                    "ORIGINAL URL:",
                    original_url
                )

                print(
                    "YOULA URL:",
                    resolved_url
                )

                print(
                    "============================"
                )

                delivery_attempted = False
                try:

                    # -------------------------------------------------
                    # Парсим Youla
                    # -------------------------------------------------

                    youla_data = parse_youla(
                        resolved_url
                    )

                    print(
                        "YOULA PHOTOS:",
                        len(
                            youla_data.get(
                                "photos",
                                []
                            )
                        )
                    )

                    # =================================================
                    # НОРМАЛИЗАЦИЯ УЛИЦ
                    # =================================================

                    print(
                        "========== STREET NORMALIZATION =========="
                    )

                    youla_data = normalize_street_data(
                        youla_data
                    )

                    print(
                        "=========================================="
                    )

                    # =================================================
                    # ИЩЕМ ТЕЛЕФОН
                    # =================================================

                    owner_phone = find_phone_number(
                        youla_data.get(
                            "state",
                            {}
                        )
                    )

                    if owner_phone:

                        print(
                            "📞 ТЕЛЕФОН НАЙДЕН:",
                            owner_phone
                        )

                    else:

                        print(
                            "📞 ТЕЛЕФОН НЕ НАЙДЕН"
                        )

                    # -------------------------------------------------
                    # Формируем текст объявления
                    # -------------------------------------------------

                    answer = format_youla_text(
                        youla_data
                    )

                    # Адрес уже нормализован в youla_data выше.
                    # Не прогоняем через normalize_street_name весь текст:
                    # функция схлопывает переносы строк и портит формат Telegram.

                    # -------------------------------------------------
                    # Если телефон найден
                    # -------------------------------------------------

                    if owner_phone:

                        answer += (
                            "\n\n"
                            "📞 Телефон собственника: "
                            f"{owner_phone}"
                        )

                    photos = youla_data.get(
                        "photos",
                        []
                    )

                    # =================================================
                    # ЕСТЬ ФОТОГРАФИИ
                    # =================================================

                    delivery_attempted = True
                    delivery_state = None
                    response = None

                    if photos:
                        if len(photos) == 1:
                            endpoint = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendPhoto"
                            send_kwargs = {
                                "json": {
                                    "chat_id": chat_id,
                                    "photo": photos[0],
                                    "caption": answer[:1024],
                                    "parse_mode": "HTML",
                                },
                                "timeout": 60,
                            }
                        else:
                            media = []
                            for i, photo_url in enumerate(photos[:10]):
                                item = {"type": "photo", "media": photo_url}
                                if i == 0:
                                    item["caption"] = answer[:1024]
                                    item["parse_mode"] = "HTML"
                                media.append(item)
                            endpoint = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMediaGroup"
                            send_kwargs = {
                                "data": {
                                    "chat_id": chat_id,
                                    "media": json.dumps(media),
                                },
                                "timeout": 60,
                            }

                        delivery_state, response = _telegram_post_state(
                            endpoint, **send_kwargs
                        )
                        if delivery_state is False:
                            app.logger.warning(
                                "YOULA media delivery was definitively rejected; "
                                "trying one text fallback"
                            )
                            delivery_state, response = _telegram_post_state(
                                f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                                json={
                                    "chat_id": chat_id,
                                    "text": answer[:4096],
                                    "parse_mode": "HTML",
                                },
                                timeout=60,
                            )
                    else:
                        delivery_state, response = _telegram_post_state(
                            f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                            json={
                                "chat_id": chat_id,
                                "text": answer[:4096],
                                "parse_mode": "HTML",
                            },
                            timeout=60,
                        )

                    if delivery_state is True:
                        try:
                            prepare_response = send_prepare_message(
                                TG_BOT_TOKEN, chat_id, youla_data
                            )
                            if not prepare_response.ok:
                                app.logger.error(
                                    "YOULA VK PREPARE FAILED: HTTP %s; response=%s",
                                    prepare_response.status_code,
                                    prepare_response.text[:500],
                                )
                        except Exception:
                            app.logger.exception("YOULA VK PREPARE ERROR")

                        try:
                            database_response = send_database_prepare_message(
                                TG_BOT_TOKEN, chat_id, youla_data
                            )
                            if not database_response.ok:
                                app.logger.error(
                                    "YOULA DATABASE PREPARE FAILED: HTTP %s; response=%s",
                                    database_response.status_code,
                                    database_response.text[:500],
                                )
                        except Exception:
                            app.logger.exception("YOULA DATABASE PREPARE ERROR")
                    elif delivery_state is None:
                        app.logger.error(
                            "YOULA Telegram delivery outcome is unknown; "
                            "suppressing every secondary notification"
                        )
                    else:
                        app.logger.error(
                            "YOULA Telegram delivery was rejected; "
                            "no VK preparation actions were sent"
                        )

                except Exception as e:
                    app.logger.exception("YOULA processing failed")
                    if not delivery_attempted:
                        # Parsing/formatting failed before any listing send was attempted.
                        _telegram_post_state(
                            f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                            json={
                                "chat_id": chat_id,
                                "text": "Не удалось обработать объявление Youla.",
                            },
                            timeout=60,
                        )
                    else:
                        # A Telegram request may already have been accepted.
                        # Never send a second error message after that point.
                        app.logger.error(
                            "YOULA delivery was already attempted; "
                            "suppressing secondary error notification (%s)",
                            type(e).__name__,
                        )

            # ==================================================
            # CIAN: объявление открывает локальный Playwright worker.
            # ==================================================

            elif resolved_url and _is_cian_host(resolved_url):

                print("========== CIAN QUEUE ==========")
                print("ORIGINAL URL:", original_url)
                print("CIAN URL:", resolved_url)

                try:
                    job_id = enqueue(resolved_url, chat_id)
                    ack = requests.post(
                        f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                        json={
                            "chat_id": chat_id,
                            "text": "Объявление Циан принято в обработку."
                        },
                        timeout=30
                    )
                    try:
                        ack_data = ack.json()
                    except ValueError:
                        ack_data = {}
                    if not ack.ok or not ack_data.get("ok"):
                        app.logger.error(
                            "CIAN QUEUE ACK FAILED: HTTP %s; response=%s",
                            ack.status_code,
                            ack.text[:500],
                        )
                    print("CIAN QUEUED:", job_id)

                except Exception:
                    app.logger.exception("CIAN QUEUE ERROR")
                    try:
                        requests.post(
                            f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                            json={
                                "chat_id": chat_id,
                                "text": "Не удалось поставить объявление Циан в очередь."
                            },
                            timeout=30
                        )
                    except Exception:
                        app.logger.exception("Failed to notify about Cian enqueue error")

                return jsonify({"ok": True})

            # AVITO
            # ==================================================

            elif resolved_url and _is_avito_host(resolved_url):

                print(
                    "========== AVITO =========="
                )

                print(
                    "ORIGINAL URL:",
                    original_url
                )

                print(
                    "AVITO URL:",
                    resolved_url
                )

                print(
                    "============================"
                )

                try:
                    job_id = enqueue(resolved_url, chat_id)
                    r = requests.post(
                        f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                        json={
                            "chat_id": chat_id,
                            "text": "Объявление Avito принято в обработку."
                        },
                        timeout=30
                    )
                    print("AVITO QUEUED:", job_id, "TELEGRAM:", r.status_code)

                except Exception as e:
                    print("AVITO QUEUE ERROR:", repr(e))
                    requests.post(
                        f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                        json={
                            "chat_id": chat_id,
                            "text": "Не удалось поставить объявление Avito в очередь."
                        },
                        timeout=30
                    )


            # ==================================================

            else:

                answer = (
                    "Получил сообщение:\n\n"
                    f"{text}"
                )

                r = requests.post(
                    f"https://api.telegram.org/"
                    f"bot{TG_BOT_TOKEN}/sendMessage",
                    json={
                        "chat_id": chat_id,
                        "text": answer
                    },
                    timeout=60
                )

        print(
            "TELEGRAM SEND:",
            r.status_code
        )

        print(
            r.text
        )

    return jsonify({
        "ok": True
    })


# AVITO WORKER API
# ============================================================
from threading import Lock

WORKER_SECRET = os.getenv("LOCAL_SERVER_SECRET", "").strip()

@app.get("/health")
def health():
    return jsonify({"status": "ok", "server": "render"})

def worker_authorized():
    supplied = request.headers.get("X-Local-Secret", "")
    return bool(WORKER_SECRET) and supplied == WORKER_SECRET

@app.post("/worker/claim")
def worker_claim():
    if not worker_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    job = claim()
    return jsonify({"status": "ok", "job": job})

@app.post("/worker/complete/<job_id>")
def worker_complete(job_id):
    import base64
    from io import BytesIO
    from listing_format import filter_characteristics, format_rooms

    if not worker_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401

    job = get_job(job_id)
    if not job:
        return jsonify({"status": "error", "message": "Not found"}), 404

    payload = request.get_json(silent=True) or {}
    result = payload.get("result") or {}

    # Prevent duplicate or concurrent Telegram delivery attempts.
    if not begin_send(job_id):
        return jsonify({
            "status": "error",
            "message": "Job is not available for sending",
        }), 409

    delivery_attempted = False

    if result.get("diagnostic_only"):
        diagnostic_text = (
            "⚠️ Не удалось получить данные объявления.\n"
            f"Причина: {result.get('reason') or 'Неизвестная ошибка'}\n"
            f"Доступ: {result.get('access') or 'не определён'}\n"
            f"Ссылка: {result.get('url') or job.get('url') or ''}"
        )
        delivery_attempted = True
        delivery_state, diagnostic_response = _telegram_post_state(
            f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
            json={"chat_id": job["chat_id"], "text": diagnostic_text},
            timeout=30,
        )
        if delivery_state is None:
            complete(job_id, {
                "sent": None,
                "delivery_state": "unknown",
                "diagnostic": True,
            })
            return jsonify({"status": "unknown", "delivery_state": "unknown"}), 200
        if delivery_state is False:
            release_send(job_id)
            return jsonify({"status": "error", "message": "Diagnostic send rejected"}), 502
        complete(job_id, {"sent": True, "diagnostic": True})
        return jsonify({"status": "ok", "diagnostic": True})

    parts = []
    if result.get("title"):
        parts.append("<b>" + html.escape(str(result["title"])) + "</b>")
    if result.get("price"):
        parts.append(f"💰 Цена: {html.escape(str(result['price']))} ₽")

    room_label = format_rooms(result.get("rooms") or result.get("title"))
    if room_label:
        parts.append(f"🏠 {html.escape(room_label)}")

    if result.get("address"):
        parts.append(f"📍 Адрес: {html.escape(str(result['address']))}")
    if result.get("district"):
        parts.append(f"🏘 Район: {html.escape(str(result['district']))}")

    source = str(result.get("source") or "").lower()
    financial_fields = [
        ("area", "Общая площадь"),
        ("floor", "Этаж"),
        ("total_floors", "Этажность дома"),
    ]
    if source == "cian":
        financial_fields.extend([
            ("deposit", "Залог"),
            ("prepayment", "Предоплата"),
            ("utilities", "Оплата ЖКХ"),
            ("phone", "Телефон"),
        ])
    else:
        financial_fields.extend([
            ("deposit", "Залог"),
            ("prepayment", "Предоплата"),
        ])

    for key, label in financial_fields:
        value = str(result.get(key) or "").strip()
        if value:
            parts.append(f"{label}: {html.escape(value)}")

    if result.get("latitude") and result.get("longitude"):
        parts.append(
            f"🌐 Координаты: {html.escape(str(result['latitude']))}, "
            f"{html.escape(str(result['longitude']))}"
        )

    characteristics = filter_characteristics(result.get("characteristics"))
    if characteristics:
        parts.append("Характеристики:")
        for item in characteristics:
            value = item.get("display_value")
            if value in (None, ""):
                value = item.get("value")
            if value not in (None, ""):
                label = html.escape(str(item.get("title") or ""))
                parts.append(f"• {label}: {html.escape(str(value))}")

    if result.get("description"):
        parts.append("\n" + html.escape(str(result["description"])))

    url = result.get("url") or job["url"]
    source_label = "Циан" if source == "cian" else "Авито"
    parts.append(
        f'\n🔗 <a href="{html.escape(str(url), quote=True)}">'
        f'Открыть объявление на {source_label}</a>'
    )
    answer = "\n".join(parts)
    photos = result.get("photos") or []

    try:
        if photos:
            decoded_photos = [
                base64.b64decode(encoded, validate=True)
                for encoded in photos[:10]
            ]
            caption = answer.replace("<b>", "").replace("</b>", "")
            caption = re.sub(r'<a href="([^"]*)">.*?</a>', r'\1', caption, flags=re.DOTALL)
            caption = html.unescape(caption)

            caption_lines = caption.splitlines()
            financial_lines = [
                line for line in caption_lines
                if line.startswith(("Залог:", "Предоплата:"))
            ]
            other_lines = [
                line for line in caption_lines
                if not line.startswith(("Залог:", "Предоплата:"))
            ]
            financial_block = "\n".join(financial_lines)
            other_text = "\n".join(other_lines).rstrip()
            separator = "\n\n" if financial_block and other_text else ""
            available = 1024 - len(financial_block) - len(separator)
            caption = other_text[:max(0, available)].rstrip()
            if financial_block:
                caption = (
                    f"{caption}{separator}{financial_block}"
                    if caption else financial_block
                )

            if len(decoded_photos) == 1:
                endpoint = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendPhoto"
                send_kwargs = {
                    "data": {"chat_id": job["chat_id"], "caption": caption},
                    "files": {
                        "photo": (
                            "listing_photo_0.jpg",
                            BytesIO(decoded_photos[0]),
                            "image/jpeg",
                        )
                    },
                    "timeout": 120,
                }
            else:
                media, files = [], []
                for i, photo_bytes in enumerate(decoded_photos):
                    photo_stream = BytesIO(photo_bytes)
                    photo_stream.name = f"listing_photo_{i}.jpg"
                    files.append((f"photo{i}", (photo_stream.name, photo_stream, "image/jpeg")))
                    item = {"type": "photo", "media": f"attach://photo{i}"}
                    if i == 0:
                        item["caption"] = caption
                    media.append(item)
                endpoint = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMediaGroup"
                send_kwargs = {
                    "data": {
                        "chat_id": job["chat_id"],
                        "media": json.dumps(media),
                    },
                    "files": files,
                    "timeout": 120,
                }

            delivery_attempted = True
            delivery_state, response = _telegram_post_state(endpoint, **send_kwargs)
            if delivery_state is False:
                app.logger.warning(
                    "Worker media delivery was definitively rejected; "
                    "trying one text fallback"
                )
                delivery_state, response = _telegram_post_state(
                    f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                    json={
                        "chat_id": job["chat_id"],
                        "text": answer[:4096],
                        "parse_mode": "HTML",
                    },
                    timeout=60,
                )
        else:
            delivery_attempted = True
            delivery_state, response = _telegram_post_state(
                f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                json={
                    "chat_id": job["chat_id"],
                    "text": answer[:4096],
                    "parse_mode": "HTML",
                },
                timeout=60,
            )

        if delivery_state is None:
            app.logger.error(
                "Worker job %s has unknown Telegram delivery outcome; "
                "suppressing automatic retry",
                job_id,
            )
            complete(job_id, {"sent": None, "delivery_state": "unknown"})
            return jsonify({"status": "unknown", "delivery_state": "unknown"}), 200

        if delivery_state is False:
            app.logger.error(
                "Worker job %s Telegram delivery was definitively rejected",
                job_id,
            )
            release_send(job_id)
            return jsonify({"status": "error", "message": "Telegram send rejected"}), 502

        complete(job_id, {"sent": True})
        if WORKER_VK_ACTIONS_ENABLED:
            try:
                prepare_response = send_prepare_message(
                    TG_BOT_TOKEN, job["chat_id"], result
                )
                if not prepare_response.ok:
                    app.logger.error(
                        "VK preparation message failed: HTTP %s; response=%s",
                        prepare_response.status_code,
                        prepare_response.text[:500],
                    )
            except Exception:
                app.logger.exception("VK preparation message failed")

            try:
                database_response = send_database_prepare_message(
                    TG_BOT_TOKEN, job["chat_id"], result
                )
                if not database_response.ok:
                    app.logger.error(
                        "VK database preparation failed: HTTP %s; response=%s",
                        database_response.status_code,
                        database_response.text[:500],
                    )
            except Exception:
                app.logger.exception("VK database preparation failed")
        else:
            app.logger.info(
                "Worker VK actions are disabled by WORKER_VK_ACTIONS_ENABLED"
            )

        return jsonify({"status": "ok"})
    except Exception as exc:
        app.logger.exception("Worker completion failed")
        if delivery_attempted:
            # Once a Telegram request was attempted, its outcome must not be
            # retried automatically unless a confirmed rejection was received.
            complete(job_id, {"sent": None, "delivery_state": "unknown"})
            return jsonify({"status": "unknown", "delivery_state": "unknown"}), 200
        release_send(job_id)
        return jsonify({"status": "error", "message": str(exc)[:500]}), 500

@app.post("/worker/fail/<job_id>")
def worker_fail(job_id):
    if not worker_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    job = get_job(job_id)
    if not job:
        return jsonify({"status": "error", "message": "Not found"}), 404

    payload = request.get_json(silent=True) or {}
    if not fail(job_id, payload.get("error", "Unknown error")):
        return jsonify({
            "status": "error",
            "message": "Job cannot be failed from its current state",
        }), 409

    return jsonify({"status": "ok"})

@app.get("/worker/status/<job_id>")
def worker_status(job_id):
    if not worker_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    job = get_job(job_id)
    if not job:
        return jsonify({"status": "error", "message": "Not found"}), 404
    return jsonify({"status": "ok", "job": job})

@app.post("/worker/enqueue")
def worker_enqueue():
    if not worker_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    url = str(payload.get("url", "")).strip()
    chat_id = payload.get("chat_id")
    if not _is_supported_worker_url(url) or not chat_id:
        return jsonify({"status": "error", "message": "Invalid url or chat_id"}), 400
    job_id = enqueue(url, chat_id)
    return jsonify({"status": "ok", "job_id": job_id}), 202

if __name__ == "__main__":

    port = int(
        os.environ.get(
            "PORT",
            5000
        )
    )

    app.run(
        host="0.0.0.0",
        port=port
    )

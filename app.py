from flask import Flask, request, jsonify

import requests
import time
import os
import json
import re
import html

from youla_parser import parse_youla, format_youla_text
from cian_queue import enqueue_cian, claim_cian, complete_cian, fail_cian, get_cian_job
from address_utils import normalize_street_name
from vk_workflow import send_prepare_message, is_vk_callback, handle_vk_callback, handle_vk_message
from vk_database import send_database_prepare_message, is_vkdb_callback, handle_vkdb_callback, handle_vkdb_message


app = Flask(__name__)


TG_BOT_TOKEN = os.getenv("TG_BOT_TOKEN")
TG_CHANNEL_ID = os.getenv("TG_CHANNEL_ID")
PINNED_MESSAGE_ID = os.getenv("PINNED_MESSAGE_ID")

VK_CONFIRMATION_TOKEN = os.getenv("VK_CONFIRMATION_TOKEN")
VK_SECRET = os.getenv("VK_SECRET")


# ============================================================
# Защита от дублей
# ============================================================

PROCESSED_POSTS = set()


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

def resolve_url(url):

    try:

        print("========== URL RESOLVE ==========")
        print("ORIGINAL URL:", url)

        response = requests.get(
            url,
            allow_redirects=True,
            timeout=20,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 "
                    "(Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 "
                    "(KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                )
            }
        )

        resolved_url = response.url

        print(
            "RESOLVED URL:",
            resolved_url
        )

        print(
            "================================="
        )

        return resolved_url

    except Exception as e:

        print(
            "URL RESOLVE ERROR:",
            repr(e)
        )

        return url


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

    raw_text = post.get(
        "text",
        ""
    )

    text = (
        clean_text(raw_text)
        + FOOTER
    )

    attachments = post.get(
        "attachments",
        []
    )

    photos = []

    for att in attachments:

        if att.get("type") != "photo":
            continue

        sizes = (
            att.get(
                "photo",
                {}
            ).get(
                "sizes",
                []
            )
        )

        if sizes:
            photos.append(
                sizes[-1]["url"]
            )

    print(
        "VK PHOTOS:",
        len(photos)
    )

    try:

        if photos:

            media = []
            files = []

            selected_photos = photos[:10]

            for i, photo_url in enumerate(
                selected_photos
            ):

                print(
                    f"Скачиваем фото "
                    f"{i + 1}/{len(selected_photos)}"
                )

                photo_response = None

                for attempt in range(1, 4):
                    try:
                        response = requests.get(
                            photo_url,
                            timeout=(5, 10),
                            headers={
                                "User-Agent": "Mozilla/5.0"
                            }
                        )
                        response.raise_for_status()

                        content_type = response.headers.get(
                            "Content-Type", ""
                        ).lower()

                        if not content_type.startswith("image/"):
                            raise ValueError(
                                f"URL returned non-image content: {content_type}"
                            )

                        photo_response = response
                        print(f"Фото {i + 1}: скачано успешно")
                        break

                    except Exception as photo_error:
                        print(
                            f"Фото {i + 1}, попытка {attempt}/3: "
                            f"{repr(photo_error)}"
                        )

                        if attempt < 3:
                            time.sleep(attempt)

                if photo_response is None:
                    print(
                        f"Фото {i + 1}: пропускаем после 3 попыток"
                    )
                    continue

                file_name = f"photo{len(files)}.jpg"

                files.append(
                    (
                        f"photo{len(files)}",
                        (
                            file_name,
                            photo_response.content,
                            "image/jpeg"
                        )
                    )
                )

                item = {
                    "type": "photo",
                    "media": f"attach://photo{len(files) - 1}"
                }

                if not media:

                    item["caption"] = text[:1024]
                    item["parse_mode"] = "HTML"

                media.append(item)

            url = (
                f"https://api.telegram.org/"
                f"bot{TG_BOT_TOKEN}/sendMediaGroup"
            )

            payload = {
                "chat_id": TG_CHANNEL_ID,
                "media": json.dumps(media),
                "reply_to_message_id": PINNED_MESSAGE_ID,
                "allow_sending_without_reply": True
            }

            r = requests.post(
                url,
                data=payload,
                files=files,
                timeout=120
            )

            print(
                "sendMediaGroup:",
                r.status_code
            )

            print(
                r.text
            )

        else:

            url = (
                f"https://api.telegram.org/"
                f"bot{TG_BOT_TOKEN}/sendMessage"
            )

            payload = {
                "chat_id": TG_CHANNEL_ID,
                "text": text[:4096],
                "parse_mode": "HTML",
                "reply_to_message_id": PINNED_MESSAGE_ID,
                "allow_sending_without_reply": True
            }

            r = requests.post(
                url,
                data=payload,
                timeout=60
            )

            print(
                "sendMessage:",
                r.status_code
            )

            print(
                r.text
            )

    except Exception as e:

        print(
            "Ошибка TG:",
            repr(e)
        )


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

        PROCESSED_POSTS.add(
            post_id
        )

        print(
            f"✅ Отправляем опубликованную "
            f"запись {post_id} в Telegram"
        )

        send_to_tg(
            post
        )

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

            url_match = re.search(
                r"https?://[^\s]+",
                text,
                re.IGNORECASE
            )

            original_url = None
            resolved_url = None

            if url_match:

                original_url = (
                    url_match
                    .group(0)
                    .rstrip(
                        ".,!?)]}>"
                    )
                )

                # Cian URL is deliberately NOT resolved from Render:
                # even a redirect-following GET can trigger Cian anti-bot checks.
                parsed_original = re.match(
                    r"^https://(?:[a-z0-9-]+\.)*cian\.ru(?:/|$)",
                    original_url,
                    re.IGNORECASE,
                )
                if parsed_original:
                    resolved_url = original_url
                else:
                    resolved_url = resolve_url(original_url)

            # ==================================================
            # YOULA
            # ==================================================

            if (
                resolved_url
                and
                "youla.ru"
                in resolved_url.lower()
            ):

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

                    # -------------------------------------------------
                    # Дополнительная нормализация
                    # -------------------------------------------------

                    answer = normalize_street_name(
                        answer
                    )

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

                    if photos:

                        media = []

                        for i, photo_url in enumerate(
                            photos[:10]
                        ):

                            item = {
                                "type": "photo",
                                "media": photo_url
                            }

                            if i == 0:

                                item["caption"] = (
                                    answer[:1024]
                                )

                                item["parse_mode"] = (
                                    "HTML"
                                )

                            media.append(item)

                        r = requests.post(
                            f"https://api.telegram.org/"
                            f"bot{TG_BOT_TOKEN}/sendMediaGroup",
                            data={
                                "chat_id": chat_id,
                                "media": json.dumps(
                                    media
                                )
                            },
                            timeout=60
                        )

                        print(
                            "YOULA SEND MEDIA:",
                            r.status_code
                        )

                        print(
                            r.text
                        )

                    # =================================================
                    # НЕТ ФОТОГРАФИЙ
                    # =================================================

                    else:

                        r = requests.post(
                            f"https://api.telegram.org/"
                            f"bot{TG_BOT_TOKEN}/sendMessage",
                            json={
                                "chat_id": chat_id,
                                "text": answer[:4096],
                                "parse_mode": "HTML"
                            },
                            timeout=60
                        )

                        print(
                            "YOULA SEND TEXT:",
                            r.status_code
                        )

                        print(
                            r.text
                        )

                    # Предлагаем подготовить VK-черновик только после успешной отправки Youla в Telegram.
                    telegram_result = {}
                    if r.ok:
                        try:
                            telegram_result = r.json()
                        except ValueError:
                            pass

                    if r.ok and telegram_result.get("ok"):
                        try:
                            prepare_response = send_prepare_message(
                                TG_BOT_TOKEN, chat_id, youla_data
                            )
                            if not prepare_response.ok:
                                print(
                                    "YOULA VK PREPARE FAILED:",
                                    prepare_response.status_code,
                                    prepare_response.text[:500],
                                )
                        except Exception as prepare_error:
                            print("YOULA VK PREPARE ERROR:", repr(prepare_error))

                        try:
                            database_response = send_database_prepare_message(
                                TG_BOT_TOKEN, chat_id, youla_data
                            )
                            if not database_response.ok:
                                print(
                                    "YOULA DATABASE PREPARE FAILED:",
                                    database_response.status_code,
                                    database_response.text[:500],
                                )
                        except Exception as database_error:
                            print("YOULA DATABASE PREPARE ERROR:", repr(database_error))

                    else:
                        print(
                            "YOULA TELEGRAM SEND FAILED; VK BUTTON NOT SENT:",
                            r.status_code,
                            r.text[:500],
                        )

                except Exception as e:

                    print(
                        "YOULA ERROR:",
                        repr(e)
                    )

                    r = requests.post(
                        f"https://api.telegram.org/"
                        f"bot{TG_BOT_TOKEN}/sendMessage",
                        json={
                            "chat_id": chat_id,
                            "text": (
                                "Не удалось обработать "
                                "объявление Youla."
                            )
                        },
                        timeout=60
                    )

            # ==================================================
            # CIAN: queue for local Playwright worker
            # ==================================================
            elif (
                resolved_url
                and re.search(
                    r"^https://(?:[a-z0-9-]+\.)*cian\.ru(?:/|$)",
                    resolved_url,
                    re.IGNORECASE,
                )
            ):
                print("========== CIAN QUEUED FOR LOCAL WORKER ==========")
                print("CIAN URL:", resolved_url)
                try:
                    job_id = enqueue_cian(resolved_url, chat_id)
                    r = requests.post(
                        f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                        json={
                            "chat_id": chat_id,
                            "text": (
                                "Объявление Циан принято в обработку. "
                                "Локальный браузер откроет страницу на вашем компьютере."
                            ),
                        },
                        timeout=30,
                    )
                    print("CIAN QUEUED:", job_id, "TELEGRAM:", r.status_code)
                except Exception as e:
                    print("CIAN QUEUE ERROR:", repr(e))
                    requests.post(
                        f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                        json={
                            "chat_id": chat_id,
                            "text": "Не удалось поставить объявление Циан в очередь.",
                        },
                        timeout=30,
                    )
                return jsonify({"ok": True})

            # AVITO
            # ==================================================

            elif (
                resolved_url
                and
                "avito.ru"
                in resolved_url.lower()
            ):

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


# ============================================================
# Запуск
# ============================================================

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

# ============================================================
# CIAN LOCAL WORKER API
# ============================================================

@app.post("/cian-worker/claim")
def cian_worker_claim():
    if not worker_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    return jsonify({"status": "ok", "job": claim_cian()})


@app.post("/cian-worker/complete/<job_id>")
def cian_worker_complete(job_id):
    import base64
    from io import BytesIO

    if not worker_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401

    job = get_cian_job(job_id)
    if not job:
        return jsonify({"status": "error", "message": "Not found"}), 404

    payload = request.get_json(silent=True) or {}
    result = payload.get("result") or {}
    parts = ["<b>Объявление Циан</b>"]

    for key, label in (
        ("title", "🏠"),
        ("price", "💰 Цена:"),
        ("address", "📍 Адрес:"),
        ("description", "📝"),
    ):
        value = str(result.get(key) or "").strip()
        if value:
            parts.append(f"{label} {html.escape(value)}")

    listing_url = result.get("url") or job["url"]
    parts.append(
        f'🔗 <a href="{html.escape(str(listing_url), quote=True)}">'
        "Открыть объявление на Циан</a>"
    )
    answer = "\n\n".join(parts)
    photos = result.get("photos") or []

    try:
        # Send the text report first so it is delivered even if an album fails.
        message_response = requests.post(
            f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
            json={
                "chat_id": job["chat_id"],
                "text": answer[:4096],
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
            timeout=60,
        )
        if not message_response.ok:
            app.logger.error(
                "Cian Telegram message failed: HTTP %s; response=%s",
                message_response.status_code,
                message_response.text[:1000],
            )
            return jsonify({"status": "error", "message": "Telegram message failed"}), 502

        for batch_start in range(0, len(photos), 10):
            batch = photos[batch_start:batch_start + 10]

            if len(batch) == 1:
                photo = BytesIO(base64.b64decode(batch[0]))
                photo.name = f"cian_photo_{batch_start + 1}.jpg"
                photo_response = requests.post(
                    f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendPhoto",
                    data={"chat_id": job["chat_id"]},
                    files={"photo": (photo.name, photo, "image/jpeg")},
                    timeout=120,
                )
            else:
                media = []
                files = []
                for index, encoded in enumerate(batch):
                    file_key = f"cian_photo_{index}"
                    photo = BytesIO(base64.b64decode(encoded))
                    photo.name = f"cian_photo_{batch_start + index + 1}.jpg"
                    files.append((file_key, (photo.name, photo, "image/jpeg")))
                    media.append({"type": "photo", "media": f"attach://{file_key}"})

                photo_response = requests.post(
                    f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMediaGroup",
                    data={
                        "chat_id": job["chat_id"],
                        "media": json.dumps(media),
                    },
                    files=files,
                    timeout=120,
                )

            if not photo_response.ok:
                app.logger.error(
                    "Cian Telegram photo upload failed: HTTP %s; response=%s",
                    photo_response.status_code,
                    photo_response.text[:1000],
                )
                return jsonify({"status": "error", "message": "Telegram photo upload failed"}), 502

        complete_cian(job_id, {"sent": True, "photos": len(photos)})
        return jsonify({"status": "ok"})
    except Exception as exc:
        app.logger.exception("Cian worker completion failed")
        return jsonify({"status": "error", "message": str(exc)[:500]}), 500


@app.post("/cian-worker/fail/<job_id>")
def cian_worker_fail(job_id):
    if not worker_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    error = str(payload.get("error", "Unknown error"))[:1000]
    job = get_cian_job(job_id)
    fail_cian(job_id, error)
    if job:
        try:
            requests.post(
                f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                json={
                    "chat_id": job["chat_id"],
                    "text": (
                        "Не удалось обработать объявление Циан локальным парсером. "
                        "Проверь окно Chrome и журнал cian_worker.log.\n"
                        f"Причина: {error[:700]}"
                    ),
                },
                timeout=30,
            )
        except Exception:
            app.logger.exception("Failed to notify Telegram about Cian worker error")
    return jsonify({"status": "ok"})


# ============================================================
# AVITO WORKER API
# ============================================================
from avito_queue import enqueue, claim, complete, fail, get_job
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

    for key, label in (
        ("area", "Общая площадь"),
        ("floor", "Этаж"),
        ("total_floors", "Этажность дома"),
        ("deposit", "Предоплата"),
    ):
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
    parts.append(
        f'\n🔗 <a href="{html.escape(str(url), quote=True)}">'
        'Открыть объявление на Авито</a>'
    )
    answer = "\n".join(parts)
    photos = result.get("photos") or []

    try:
        if photos:
            media, files = [], []
            for i, encoded in enumerate(photos[:10]):
                photo = BytesIO(base64.b64decode(encoded))
                photo.name = f"avito_photo_{i}.jpg"
                files.append((f"photo{i}", (photo.name, photo, "image/jpeg")))
                item = {"type": "photo", "media": f"attach://photo{i}"}
                if i == 0:
                    caption = answer.replace("<b>", "").replace("</b>", "")
                    caption = re.sub(r'<a href="([^"]*)">.*?</a>', r'\1', caption, flags=re.DOTALL)
                    item["caption"] = html.unescape(caption)[:1024]
                media.append(item)

            response = requests.post(
                f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMediaGroup",
                data={"chat_id": job["chat_id"], "media": json.dumps(media)},
                files=files,
                timeout=120,
            )
        else:
            response = requests.post(
                f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                json={"chat_id": job["chat_id"], "text": answer[:4096], "parse_mode": "HTML"},
                timeout=60,
            )

        if not response.ok:
            app.logger.error("Telegram send failed: HTTP %s; response=%s", response.status_code, response.text[:1000])
            return jsonify({"status": "error", "message": "Telegram send failed"}), 502

        complete(job_id, {"sent": True})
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

        return jsonify({"status": "ok"})
    except Exception as exc:
        app.logger.exception("Worker completion failed")
        return jsonify({"status": "error", "message": str(exc)[:500]}), 500

@app.post("/worker/fail/<job_id>")
def worker_fail(job_id):
    if not worker_authorized():
        return jsonify({"status": "error", "message": "Unauthorized"}), 401
    payload = request.get_json(silent=True) or {}
    fail(job_id, payload.get("error", "Unknown error"))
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
    if not url.startswith(("https://www.avito.ru/", "https://avito.ru/")) or not chat_id:
        return jsonify({"status": "error", "message": "Invalid url or chat_id"}), 400
    job_id = enqueue(url, chat_id)
    return jsonify({"status": "ok", "job_id": job_id}), 202
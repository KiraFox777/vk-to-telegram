from flask import Flask, request, jsonify

import requests
import time
import os
import json
import re
import html

from youla_parser import parse_youla, format_youla_text
from avito_parser import parse_avito
from cian_parser import probe_cian_listing, crop_cian_photo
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

                resolved_url = resolve_url(
                    original_url
                )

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

            # ==================================================
            # CIAN
            # ==================================================

            elif (
                resolved_url
                and re.search(
                    r"^https://(?:[a-z0-9-]+\.)*cian\.ru(?:/|$)",
                    resolved_url,
                    re.IGNORECASE
                )
            ):

                print("========== CIAN ==========")
                print("ORIGINAL URL:", original_url)
                print("CIAN URL:", resolved_url)

                try:
                    result = probe_cian_listing(resolved_url)

                    report_lines = [
                        "\u0414\u0438\u0430\u0433\u043d\u043e\u0441\u0442\u0438\u043a\u0430 \u043e\u0431\u044a\u044f\u0432\u043b\u0435\u043d\u0438\u044f \u0426\u0438\u0430\u043d",
                        f"\u0414\u043e\u0441\u0442\u0443\u043f: {result.get('access', 'unknown')}",
                        f"HTTP: {result.get('status_code', '')}",
                        f"\u0417\u0430\u0433\u043e\u043b\u043e\u0432\u043e\u043a: {result.get('title') or '\u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d'}",
                        f"\u0426\u0435\u043d\u0430: {result.get('price') or '\u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d\u0430'}",
                        f"\u0410\u0434\u0440\u0435\u0441: {result.get('address') or '\u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d'}",
                        f"\u0424\u043e\u0442\u043e\u0433\u0440\u0430\u0444\u0438\u0439: {result.get('images_count', 0)}",
                        f"\u041e\u043f\u0438\u0441\u0430\u043d\u0438\u0435: {result.get('description') or '\u043d\u0435 \u043d\u0430\u0439\u0434\u0435\u043d\u043e'}",
                        f"\u041f\u0440\u0438\u0447\u0438\u043d\u0430: {result.get('reason') or '\u043d\u0435\u0442'}",
                    ]

                    report = "\n".join(report_lines)

                    r = requests.post(
                        f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                        json={
                            "chat_id": chat_id,
                            "text": report[:4096]
                        },
                        timeout=30
                    )

                    print("CIAN RESULT:", result)
                    print("CIAN TELEGRAM:", r.status_code)
                    # Download, crop and send Cian photos.
                    image_urls = result.get("image_urls") or []
                    cropped_photos = []

                    for photo_index, photo_url in enumerate(image_urls):
                        try:
                            photo_response = requests.get(
                                photo_url,
                                timeout=(5, 20),
                                headers={"User-Agent": "Mozilla/5.0"}
                            )
                            photo_response.raise_for_status()

                            content_type = photo_response.headers.get(
                                "Content-Type", ""
                            ).lower()

                            if not content_type.startswith("image/"):
                                raise ValueError(
                                    f"URL returned non-image content: {content_type}"
                                )

                            cropped_bytes = crop_cian_photo(
                                photo_response.content
                            )
                            cropped_photos.append(cropped_bytes)

                            print(
                                f"CIAN PHOTO {photo_index + 1}: "
                                f"downloaded and cropped"
                            )

                        except Exception as photo_error:
                            print(
                                f"CIAN PHOTO {photo_index + 1} ERROR:",
                                repr(photo_error)
                            )

                    for batch_start in range(0, len(cropped_photos), 10):
                        photo_batch = cropped_photos[batch_start:batch_start + 10]

                        try:
                            if len(photo_batch) == 1:
                                photo_result = requests.post(
                                    f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendPhoto",
                                    data={"chat_id": chat_id},
                                    files={
                                        "photo": (
                                            f"cian_photo_{batch_start + 1}.jpg",
                                            photo_batch[0],
                                            "image/jpeg"
                                        )
                                    },
                                    timeout=120
                                )
                            else:
                                media = []
                                files = []

                                for batch_index, photo_bytes in enumerate(photo_batch):
                                    attach_name = f"photo{batch_index}"

                                    media.append({
                                        "type": "photo",
                                        "media": f"attach://{attach_name}"
                                    })

                                    files.append((
                                        attach_name,
                                        (
                                            f"cian_photo_{batch_start + batch_index + 1}.jpg",
                                            photo_bytes,
                                            "image/jpeg"
                                        )
                                    ))

                                photo_result = requests.post(
                                    f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMediaGroup",
                                    data={
                                        "chat_id": chat_id,
                                        "media": json.dumps(media)
                                    },
                                    files=files,
                                    timeout=120
                                )

                            print(
                                "CIAN PHOTO SEND:",
                                photo_result.status_code,
                                photo_result.text[:500]
                            )

                        except Exception as send_error:
                            print("CIAN PHOTO SEND ERROR:", repr(send_error))

                    telegram_result = {}
                    if r.ok:
                        try:
                            telegram_result = r.json()
                        except ValueError:
                            pass

                    if r.ok and telegram_result.get("ok"):
                        result["url"] = resolved_url
                        result["total_floors"] = result.get("floors") or result.get("total_floors") or ""
                        result["owner_phone"] = result.get("owner_phone") or ""
                        result["phone"] = result.get("phone") or ""
                        result["photos"] = [
                            base64.b64encode(photo).decode("ascii")
                            for photo in cropped_photos[:10]
                        ]

                        try:
                            prepare_response = send_prepare_message(TG_BOT_TOKEN, chat_id, result)
                            if not prepare_response.ok:
                                print("CIAN VK PREPARE FAILED:", prepare_response.status_code, prepare_response.text[:500])
                        except Exception as prepare_error:
                            print("CIAN VK PREPARE ERROR:", repr(prepare_error))

                        try:
                            database_response = send_database_prepare_message(TG_BOT_TOKEN, chat_id, result)
                            if not database_response.ok:
                                print("CIAN DATABASE PREPARE FAILED:", database_response.status_code, database_response.text[:500])
                        except Exception as database_error:
                            print("CIAN DATABASE PREPARE ERROR:", repr(database_error))

                except Exception as e:
                    print("CIAN ERROR:", repr(e))

                    r = requests.post(
                        f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                        json={
                            "chat_id": chat_id,
                            "text": f"Cian check failed: {str(e)[:500]}"
                        },
                        timeout=30
                    )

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

    if result.get("diagnostic_only"):
        diagnostic_text = (
            "⚠️ Не удалось получить данные объявления.\n"
            f"Причина: {result.get('reason') or 'Неизвестная ошибка'}\n"
            f"Доступ: {result.get('access') or 'не определён'}\n"
            f"Ссылка: {result.get('url') or job.get('url') or ''}"
        )
        try:
            diagnostic_response = requests.post(
                f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
                json={"chat_id": job["chat_id"], "text": diagnostic_text},
                timeout=30,
            )
            if not diagnostic_response.ok:
                return jsonify({"status": "error", "message": "Diagnostic send failed"}), 502
            complete(job_id, {"sent": True, "diagnostic": True})
            return jsonify({"status": "ok", "diagnostic": True})
        except Exception as diagnostic_error:
            app.logger.exception("Diagnostic notification failed")
            return jsonify({"status": "error", "message": str(diagnostic_error)[:500]}), 500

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
        financial_fields.append(("deposit", "Предоплата"))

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
    if not url.startswith(("https://www.avito.ru/", "https://avito.ru/", "https://www.cian.ru/", "https://cian.ru/")) or not chat_id:
        return jsonify({"status": "error", "message": "Invalid url or chat_id"}), 400
    job_id = enqueue(url, chat_id)
    return jsonify({"status": "ok", "job_id": job_id}), 202

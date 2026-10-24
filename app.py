from flask import Flask, request, jsonify

import requests
import time
import os
import json
import re

from youla_parser import parse_youla, format_youla_text
from avito_parser import parse_avito
from address_utils import normalize_street_name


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

    print(
        json.dumps(
            data,
            ensure_ascii=False,
            indent=2
        )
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

    message = data.get(
        "message"
    )

    if message:

        chat_id = message["chat"]["id"]

        text = message.get(
            "text",
            ""
        ).strip()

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

                    # -------------------------------------------------
                    # Парсим Avito
                    # -------------------------------------------------

                    avito_data = parse_avito(
                        resolved_url
                    )

                    print(
                        "AVITO PHOTOS:",
                        len(
                            avito_data.get(
                                "photos",
                                []
                            )
                        )
                    )

                    # -------------------------------------------------
                    # Формируем текст
                    # -------------------------------------------------

                    title = avito_data.get(
                        "title",
                        ""
                    )

                    price = avito_data.get(
                        "price",
                        ""
                    )

                    address = avito_data.get(
                        "address",
                        ""
                    )
                    district = avito_data.get(
                        "district",
                        ""
                    )
                    description = avito_data.get(
                        "description",
                        ""
                    )

                    latitude = avito_data.get(
                        "latitude",
                        ""
                    )

                    longitude = avito_data.get(
                        "longitude",
                        ""
                    )

                    answer_parts = []

                    if title:
                        answer_parts.append(
                            f"<b>{title}</b>"
                        )

                    if price:
                        answer_parts.append(
                            f"💰 Цена: {price} ₽"
                        )

                    if address:
                        answer_parts.append(
                            f"📍 Адрес: {address}"
                        )
                    if district:
                        answer_parts.append(
                            f"🏘 Район: {district}"
                        )
                    if latitude and longitude:
                        answer_parts.append(
                            f"🌐 Координаты: "
                            f"{latitude}, {longitude}"
                        )

                    if description:
                        answer_parts.append(
                            f"\n{description}"
                        )

                    answer_parts.append(
                        f'\n🔗 <a href="{resolved_url}">'
                        f"Открыть объявление на Авито"
                        f"</a>"
                    )

                    answer = "\n".join(
                        answer_parts
                    )

                    # -------------------------------------------------
                    # Фотографии Avito
                    #
                    # parse_avito() уже скачал их,
                    # обрезал снизу на 10%
                    # и вернул BytesIO
                    # -------------------------------------------------

                    photos = avito_data.get(
                        "photos",
                        []
                    )

                    if photos:

                        media = []
                        files = []

                        selected_photos = photos[:10]

                        for i, photo_file in enumerate(
                            selected_photos
                        ):

                            print(
                                f"AVITO TG PHOTO "
                                f"{i + 1}/{len(selected_photos)}"
                            )

                            # На всякий случай возвращаем
                            # указатель файла в начало
                            photo_file.seek(0)

                            file_name = (
                                f"avito_photo_{i}.jpg"
                            )

                            files.append(
                                (
                                    f"avito_photo_{i}",
                                    (
                                        file_name,
                                        photo_file,
                                        "image/jpeg"
                                    )
                                )
                            )

                            item = {
                                "type": "photo",
                                "media": (
                                    f"attach://"
                                    f"avito_photo_{i}"
                                )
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
                            files=files,
                            timeout=120
                        )

                        print(
                            "AVITO SEND MEDIA:",
                            r.status_code
                        )

                        print(
                            r.text
                        )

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
                            "AVITO SEND TEXT:",
                            r.status_code
                        )

                        print(
                            r.text
                        )

                except Exception as e:

                    print(
                        "AVITO ERROR:",
                        repr(e)
                    )

                    r = requests.post(
                        f"https://api.telegram.org/"
                        f"bot{TG_BOT_TOKEN}/sendMessage",
                        json={
                            "chat_id": chat_id,
                            "text": (
                                "Не удалось обработать "
                                "объявление Avito."
                            )
                        },
                        timeout=60
                    )

            # ==================================================
            # ОБЫЧНОЕ СООБЩЕНИЕ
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

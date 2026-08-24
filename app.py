from flask import Flask, request, jsonify
import requests
import os
import json
import re

from youla_parser import parse_youla, format_youla_text

app = Flask(__name__)

TG_BOT_TOKEN = os.getenv('TG_BOT_TOKEN')
TG_CHANNEL_ID = os.getenv('TG_CHANNEL_ID')
PINNED_MESSAGE_ID = os.getenv('PINNED_MESSAGE_ID')

VK_CONFIRMATION_TOKEN = os.getenv('VK_CONFIRMATION_TOKEN')
VK_SECRET = os.getenv('VK_SECRET')

# Защита от дублей
PROCESSED_POSTS = set()

# Контакты
FOOTER = """

📞 Контакты:
VK: https://vk.com/id89740500
Телефон: 89631004508
"""


def clean_text(text):
    if not text:
        return ""

    text = re.sub(r'\[id\d+\|.*?\]', '', text)
    text = re.sub(r'@id\d+', '', text)
    text = re.sub(r'https?://vk\.com/\S+', '', text)
    text = re.sub(r'\s+', ' ', text).strip()

    return text


def send_to_tg(post):
    raw_text = post.get('text', '')
    text = clean_text(raw_text) + FOOTER

    attachments = post.get('attachments', [])

    photos = []
    for att in attachments:
        if att.get('type') == 'photo':
            sizes = att.get('photo', {}).get('sizes', [])
            if sizes:
                photos.append(sizes[-1]['url'])

    try:
        if photos:
            media = []

            for i, photo_url in enumerate(photos[:10]):
                media.append({
                    "type": "photo",
                    "media": photo_url,
                    "caption": text if i == 0 else ""
                })

            url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMediaGroup"

            payload = {
                "chat_id": TG_CHANNEL_ID,
                "media": json.dumps(media),
                "reply_to_message_id": PINNED_MESSAGE_ID,
                "allow_sending_without_reply": True
            }

            r = requests.post(url, data=payload)
            print("sendMediaGroup:", r.status_code)
            print(r.text)

        else:
            url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"

            payload = {
                "chat_id": TG_CHANNEL_ID,
                "text": text[:4096],
                "parse_mode": "HTML",
                "reply_to_message_id": PINNED_MESSAGE_ID,
                "allow_sending_without_reply": True
            }

            r = requests.post(url, data=payload)
            print("sendMessage:", r.status_code)
            print(r.text)

    except Exception as e:
        print("Ошибка TG:", e)


@app.route('/', methods=['POST'])
def vk_callback():

    data = request.get_json(silent=True)

    print("\n====================")
    print("НОВОЕ СОБЫТИЕ ОТ VK")
    print("====================")
    print(json.dumps(data, ensure_ascii=False, indent=2))
    print("====================\n")

    if not data:
        return "ok"

    # Подтверждение Callback API
    if data.get("type") == "confirmation":
        return VK_CONFIRMATION_TOKEN

    # Проверка секретного ключа
    if data.get("secret") != VK_SECRET:
        return "invalid"

    # Обработка новых записей
    if data.get("type") == "wall_post_new":

        post = data.get("object", {})

        print("post_type =", post.get("post_type"))

        # Пропускаем предложенные записи
        if post.get("post_type") != "post":
            print(f"⛔ Пропускаем запись. post_type={post.get('post_type')}")
            return "ok"

        post_id = post.get("id")

        # Защита от дублей
        if post_id in PROCESSED_POSTS:
            print(f"⚠️ Дубликат записи {post_id}, пропускаем")
            return "ok"

        PROCESSED_POSTS.add(post_id)

        print(f"✅ Отправляем опубликованную запись {post_id} в Telegram")

        send_to_tg(post)

        return "ok"


@app.route("/telegram", methods=["POST"])
def telegram_webhook():

    data = request.get_json(silent=True)

    print("========== TELEGRAM ==========")
    print(json.dumps(data, ensure_ascii=False, indent=2))
    print("==============================")

    if not data:
        return jsonify({"ok": True})

    message = data.get("message")

    if message:
        chat_id = message["chat"]["id"]
        text = message.get("text", "")

        if text == "/start":
            answer = "Привет! Бот работает ✅"

        elif "youla.ru" in text:
            youla_data = parse_youla(text)
            answer = format_youla_text(youla_data)

        else:
            answer = f"Получил сообщение:\n\n{text}"

        r = requests.post(
            f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": answer
            }
        )

        print("TELEGRAM SEND:", r.status_code)
        print(r.text)

    return jsonify({"ok": True})
    
if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)


    
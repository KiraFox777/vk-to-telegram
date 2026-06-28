from flask import Flask, request
import requests
import os
import json

app = Flask(__name__)

TG_BOT_TOKEN = os.getenv('TG_BOT_TOKEN')
TG_CHANNEL_ID = os.getenv('TG_CHANNEL_ID')
PINNED_MESSAGE_ID = os.getenv('PINNED_MESSAGE_ID')

VK_CONFIRMATION_TOKEN = os.getenv('VK_CONFIRMATION_TOKEN')
VK_SECRET = os.getenv('VK_SECRET')


# 🧠 защита от дублей (VK иногда шлёт повторно)
PROCESSED_POSTS = set()


# 📞 контакты (витрина в Telegram)
FOOTER = """

📞 Контакты:
VK: https://vk.com/id89740500
Телефон: 89631004508
"""


def send_to_tg(post):
    text = (post.get('text', '') + FOOTER).strip()
    attachments = post.get('attachments', [])

    photos = []
    for att in attachments:
        if att.get('type') == 'photo':
            sizes = att.get('photo', {}).get('sizes', [])
            if sizes:
                photo_url = sizes[-1]['url']
                photos.append(photo_url)

    try:
        # 📸 если есть фото
        if photos:
            media = []
            for i, photo_url in enumerate(photos[:10]):
                media.append({
                    "type": "photo",
                    "media": photo_url,
                    "caption": (text if i == 0 else "")
                })

            url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMediaGroup"
            payload = {
                'chat_id': TG_CHANNEL_ID,
                'media': json.dumps(media),
                'reply_to_message_id': PINNED_MESSAGE_ID,
                'allow_sending_without_reply': True
            }

            response = requests.post(url, data=payload)
            print("sendMediaGroup:", response.status_code, response.text)

        # 📝 если только текст
        else:
            url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
            payload = {
                'chat_id': TG_CHANNEL_ID,
                'text': text[:4096] if text else 'Новый пост в ВК',
                'parse_mode': 'HTML',
                'reply_to_message_id': PINNED_MESSAGE_ID,
                'allow_sending_without_reply': True
            }

            response = requests.post(url, data=payload)
            print("sendMessage:", response.status_code, response.text)

    except Exception as e:
        print("Ошибка Telegram:", e)


@app.route('/', methods=['POST'])
def vk_callback():
    data = request.get_json(silent=True)
    if not data:
        return 'ok'

    # 🔐 VK confirmation
    if data.get('type') == 'confirmation':
        return VK_CONFIRMATION_TOKEN

    # 🔐 защита webhook
    if data.get('secret') != VK_SECRET:
        return 'invalid'

    # 📦 новый пост
    if data.get('type') == 'wall_post_new':
        post = data.get('object', {})
        post_id = post.get('id')

        # 🧠 антидубль
        if post_id in PROCESSED_POSTS:
            return 'ok'

        PROCESSED_POSTS.add(post_id)

        send_to_tg(post)

    return 'ok'


if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port)

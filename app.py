from flask import Flask, request
import requests
import os

app = Flask(__name__)

TG_BOT_TOKEN = os.getenv('TG_BOT_TOKEN')
TG_CHANNEL_ID = os.getenv('TG_CHANNEL_ID')
VK_CONFIRMATION_TOKEN = os.getenv('VK_CONFIRMATION_TOKEN')
VK_SECRET = os.getenv('VK_SECRET')

def send_to_tg(post):
    text = post.get('text', '')
    attachments = post.get('attachments', [])
    
    photos = []
    for att in attachments:
        if att.get('type') == 'photo':
            # Берём самое большое фото
            photo_url = att['photo']['sizes'][-1]['url']
            photos.append(photo_url)
    
    # Если есть фото — отправляем альбомом (до 10)
    if photos:
        media = []
        for i, photo_url in enumerate(photos[:10]):
            media.append({
                "type": "photo",
                "media": photo_url,
                "caption": text if i == 0 else ""
            })
        
        url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMediaGroup"
        data = {
            'chat_id': TG_CHANNEL_ID,
            'media': str(media)  # Telegram ожидает JSON-строку
        }
        requests.post(url, json=data)  # Используем json вместо data
    else:
        # Только текст
        url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
        data = {
            'chat_id': TG_CHANNEL_ID,
            'text': text[:4096] if text else 'Новый пост в ВК'
        }
        requests.post(url, data=data)

@app.route('/', methods=['POST'])
def callback():
    data = request.get_json(silent=True)
    if not data:
        return 'ok'

    if data.get('type') == 'confirmation':
        return VK_CONFIRMATION_TOKEN

    if data.get('secret') != VK_SECRET:
        return 'invalid'

    if data.get('type') == 'wall_post_new':
        post = data.get('object', {})
        try:
            send_to_tg(post)
            print("Пост с фото отправлен")
        except Exception as e:
            print(f"Ошибка: {e}")

    return 'ok'

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port)

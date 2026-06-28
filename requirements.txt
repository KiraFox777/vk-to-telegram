from flask import Flask, request
import requests
import os

app = Flask(__name__)

# Токены из Environment Variables
TG_BOT_TOKEN = os.getenv('TG_BOT_TOKEN')
TG_CHANNEL_ID = os.getenv('TG_CHANNEL_ID')
VK_CONFIRMATION_TOKEN = os.getenv('VK_CONFIRMATION_TOKEN')
VK_SECRET = os.getenv('VK_SECRET')

def send_to_tg(text, photo_url=None):
    if photo_url:
        url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendPhoto"
        data = {
            'chat_id': TG_CHANNEL_ID,
            'photo': photo_url,
            'caption': text[:1024] if text else ''
        }
    else:
        url = f"https://api.telegram.org/bot{TG_BOT_TOKEN}/sendMessage"
        data = {
            'chat_id': TG_CHANNEL_ID,
            'text': text[:4096] if text else 'Новый пост',
            'parse_mode': 'HTML'
        }
    requests.post(url, data=data)

@app.route('/', methods=['POST'])
def callback():
    data = request.get_json(silent=True)
    if not data:
        return 'ok'

    # Подтверждение сервера
    if data.get('type') == 'confirmation':
        return VK_CONFIRMATION_TOKEN

    # Проверка секрета
    if data.get('secret') != VK_SECRET:
        return 'invalid'

    # Новый пост на стене
    if data.get('type') == 'wall_post_new':
        post = data.get('object', {})
        text = post.get('text', '')
        
        attachments = post.get('attachments', [])
        photo_url = None
        if attachments and attachments[0].get('type') == 'photo':
            photo_url = attachments[0]['photo']['sizes'][-1]['url']
        
        send_to_tg(text, photo_url)
        print("Пост отправлен в Telegram")

    return 'ok'

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port)

import json
import unittest
from unittest.mock import Mock, patch

import app as server


class TelegramVkPostDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.previous = {
            "TG_BOT_TOKEN": server.TG_BOT_TOKEN,
            "TG_CHANNEL_ID": server.TG_CHANNEL_ID,
            "PINNED_MESSAGE_ID": server.PINNED_MESSAGE_ID,
        }
        server.TG_BOT_TOKEN = "test-token"
        server.TG_CHANNEL_ID = "-100123"
        server.PINNED_MESSAGE_ID = "10"

    def tearDown(self):
        server.TG_BOT_TOKEN = self.previous["TG_BOT_TOKEN"]
        server.TG_CHANNEL_ID = self.previous["TG_CHANNEL_ID"]
        server.PINNED_MESSAGE_ID = self.previous["PINNED_MESSAGE_ID"]

    @staticmethod
    def _ok_response(result):
        response = Mock(ok=True, status_code=200)
        response.json.return_value = {"ok": True, "result": result}
        return response

    def test_splitter_preserves_every_character_and_respects_limit(self):
        original = ("Строка объявления. " * 400) + "Финал."
        chunks = server._split_telegram_text(original, 1024)

        self.assertEqual("".join(chunks), original)
        self.assertTrue(chunks)
        self.assertTrue(all(len(chunk) <= 1024 for chunk in chunks))

    def test_long_photo_post_sends_caption_and_all_continuations(self):
        raw_text = "Текст объявления " * 500
        photo_response = Mock(
            content=b"fake-image",
            headers={"Content-Type": "image/jpeg"},
        )
        photo_response.raise_for_status.return_value = None

        sent = []

        def fake_post(url, **kwargs):
            if url.endswith("/sendMediaGroup"):
                media = json.loads(kwargs["data"]["media"])
                sent.append(media[0]["caption"])
                self.assertLessEqual(len(media[0]["caption"]), 1024)
                return self._ok_response([{"message_id": 700}])

            payload = kwargs["json"]
            sent.append(payload["text"])
            self.assertLessEqual(len(payload["text"]), 4096)
            self.assertEqual(payload["reply_to_message_id"], 700)
            return self._ok_response({"message_id": 701 + len(sent)})

        with (
            patch.object(server.requests, "get", return_value=photo_response),
            patch.object(server.requests, "post", side_effect=fake_post) as post_mock,
            patch.object(server.time, "sleep"),
        ):
            server.send_to_tg({
                "text": raw_text,
                "attachments": [{
                    "type": "photo",
                    "photo": {"sizes": [{"url": "https://images.example/photo.jpg"}]},
                }],
            })

        expected = (
            server.clean_text(raw_text)
            + server.FOOTER.replace("<b>", "").replace("</b>", "")
        )
        self.assertGreater(len(sent), 1)
        self.assertEqual("".join(sent), expected)
        self.assertEqual(post_mock.call_count, len(sent))

    def test_long_text_only_post_sends_every_chunk(self):
        raw_text = "Полное объявление " * 600
        sent = []

        def fake_post(url, **kwargs):
            payload = kwargs["json"]
            sent.append(payload["text"])
            self.assertLessEqual(len(payload["text"]), 4096)
            return self._ok_response({"message_id": 900 + len(sent)})

        with patch.object(server.requests, "post", side_effect=fake_post):
            server.send_to_tg({"text": raw_text, "attachments": []})

        expected = (
            server.clean_text(raw_text)
            + server.FOOTER.replace("<b>", "").replace("</b>", "")
        )
        self.assertGreater(len(sent), 1)
        self.assertEqual("".join(sent), expected)


if __name__ == "__main__":
    unittest.main()

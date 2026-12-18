"""Regression tests for deliberate repeat additions to the legacy VK chat."""
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import vk_database as vk


class RepeatDatabaseDraftTests(unittest.TestCase):
    def setUp(self):
        self.patches = [
            patch.object(vk, "_DB_DRAFTS", {}),
            patch.object(vk, "_DB_PENDING_EDITS", {}),
            patch.object(vk, "_telegram_send"),
            patch.object(vk.requests, "post", side_effect=AssertionError("network not allowed")),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)
        self.old = {"url": "https://example.test/listing/1", "photos": ["old"]}
        self.fresh = {"url": self.old["url"], "photos": [f"new{i}" for i in range(8)]}
        self.old_id = vk._create_database_draft("42", self.old)
        vk._DB_DRAFTS[self.old_id]["status"] = "sent"

    def prepare(self):
        return vk.send_database_prepare_message("test-token", "42", self.fresh)

    def repeat_id(self):
        return next(key for key in vk._DB_DRAFTS if key != self.old_id)

    def callback(self, action, draft_id, chat_id="42"):
        return vk.handle_vkdb_callback({
            "data": f"vkdb|{action}|{draft_id}",
            "message": {"chat": {"id": chat_id}},
        }, "test-token")

    def test_sent_result_creates_new_draft_and_warns_without_sending(self):
        with patch.object(vk, "_send_database_draft") as sender:
            self.prepare()
            sender.assert_not_called()
        new_id = self.repeat_id()
        old = vk._DB_DRAFTS[self.old_id]
        new = vk._DB_DRAFTS[new_id]
        self.assertEqual(old["status"], "sent")
        self.assertEqual(old["photos"], ["old"])
        self.assertEqual(new["status"], "editing")
        self.assertEqual(new["photos"], self.fresh["photos"])
        self.assertEqual(new["repeat_of"], self.old_id)
        args = vk._telegram_send.call_args.args
        self.assertIn("Старая запись останется", args[2])
        self.assertIn("Отправить повторно", args[3][0][0]["text"])
        self.assertEqual(args[3][0][0]["callback_data"], f"vkdb|send|{new_id}")

    def test_repeated_results_reuse_one_fresh_draft(self):
        self.prepare()
        new_id = self.repeat_id()
        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(lambda _: self.prepare(), range(8)))
        self.assertEqual(set(vk._DB_DRAFTS), {self.old_id, new_id})

    def test_explicit_send_accepts_all_new_photos_once(self):
        self.prepare()
        new_id = self.repeat_id()
        with (
            patch.object(vk, "_token", return_value="mock-vk"),
            patch.object(vk, "VK_DB_GROUP_ID", "123"),
            patch.object(vk, "_upload_message_photo", side_effect=lambda token, photo, index: f"photo{index}") as upload,
            patch.object(vk, "_send_vk_message", return_value=123) as send,
            patch.object(vk, "_render_database_listing", return_value="Listing"),
        ):
            self.callback("send", new_id)
            self.callback("send", new_id)
            self.callback("send", self.old_id)
            self.assertEqual(upload.call_count, 8)
            self.assertEqual(send.call_count, 1)
            self.assertEqual(send.call_args.args[2], [f"photo{i}" for i in range(1, 9)])
        self.assertEqual(vk._DB_DRAFTS[new_id]["status"], "sent")
        self.assertEqual(vk._DB_DRAFTS[self.old_id]["status"], "sent")

    def test_active_or_unknown_send_still_blocks(self):
        for state in ("sending", "send_unknown"):
            with self.subTest(state=state):
                vk._DB_DRAFTS[self.old_id]["status"] = state
                self.prepare()
                self.assertEqual(set(vk._DB_DRAFTS), {self.old_id})
                self.assertEqual(len(vk._telegram_send.call_args.args), 3)

    def test_unknown_repeat_does_not_fall_back_to_old_sent_draft(self):
        self.prepare()
        new_id = self.repeat_id()
        vk._DB_DRAFTS[new_id]["status"] = "send_unknown"
        self.prepare()
        self.assertEqual(set(vk._DB_DRAFTS), {self.old_id, new_id})

    def test_cancel_repeat_preserves_old_and_allows_new_request(self):
        self.prepare()
        new_id = self.repeat_id()
        self.callback("cancel", new_id)
        self.assertEqual(set(vk._DB_DRAFTS), {self.old_id})
        self.prepare()
        self.assertNotEqual(self.repeat_id(), new_id)

    def test_other_chat_cannot_send_repeat(self):
        self.prepare()
        new_id = self.repeat_id()
        with patch.object(vk, "_send_database_draft") as sender:
            self.callback("send", new_id, chat_id="99")
            sender.assert_not_called()

    def test_original_first_send_prompt_unchanged(self):
        vk._DB_DRAFTS.clear()
        self.prepare()
        args = vk._telegram_send.call_args.args
        self.assertEqual(args[2], "Объявление обработано. Добавить его в базу VK?")
        self.assertEqual(args[3][0][0]["text"], "📥 Добавить в БД")


if __name__ == "__main__":
    unittest.main()

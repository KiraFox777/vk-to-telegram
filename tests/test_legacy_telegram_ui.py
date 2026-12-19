"""Offline Telegram UI regression tests for the two legacy VK editors."""
import unittest
from unittest.mock import patch

import vk_database as db
import vk_workflow as wall


class LegacyTelegramUITests(unittest.TestCase):
    def setUp(self):
        for module, name in [(db, "_DB_DRAFTS"), (db, "_DB_PENDING_EDITS"),
                             (wall, "_DRAFTS"), (wall, "_PENDING_EDITS")]:
            p = patch.object(module, name, {})
            p.start()
            self.addCleanup(p.stop)
        for module, name in [(db, "_telegram_send"), (wall, "_send_message")]:
            p = patch.object(module, name)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(db.requests, "post", side_effect=AssertionError("network not allowed"))
        p.start()
        self.addCleanup(p.stop)
        self.result = {"url": "https://example.test/1", "title": "Квартира",
                       "price": "15000", "photos": ["one", "two"], "rooms": "1"}
        self.dbid = db._create_database_draft("42", self.result)
        self.wid = wall.create_draft("42", self.result)

    def cb(self, module, data, chat="42"):
        callback = {"data": data, "message": {"chat": {"id": chat}}}
        handler = db.handle_vkdb_callback if module is db else wall.handle_vk_callback
        return handler(callback, "test")

    def buttons(self, keyboard):
        return [b for row in keyboard for b in row]

    def test_editors_keep_all_existing_actions_and_callback_lengths(self):
        dbbuttons = self.buttons(db._editor_keyboard(self.dbid, db._DB_DRAFTS[self.dbid]))
        wallbuttons = self.buttons(wall._editor_keyboard(self.wid))
        for b in dbbuttons + wallbuttons:
            self.assertLessEqual(len(b["callback_data"].encode()), 64)
        dbfields = {b["callback_data"].split("|")[-1] for b in dbbuttons if "|edit|" in b["callback_data"]}
        wallfields = {b["callback_data"].split("|")[-1] for b in wallbuttons if "|edit|" in b["callback_data"]}
        self.assertEqual(dbfields, set(db._DB_FIELDS))
        self.assertEqual(wallfields, set(wall._FIELDS))
        self.assertIn(f"vkdb|send|{self.dbid}", [b["callback_data"] for b in dbbuttons])
        self.assertIn(f"vk|publish_now|{self.wid}", [b["callback_data"] for b in wallbuttons])

    def test_separate_destination_messages(self):
        db._DB_DRAFTS.clear()
        db.send_database_prepare_message("test", "42", self.result)
        wall.send_prepare_message("test", "42", self.result)
        self.assertIn("Домики 3.0", db._telegram_send.call_args.args[2])
        self.assertIn("Стена ВКонтакте", wall._send_message.call_args.args[2])
        wall_keyboard = wall._send_message.call_args.args[3]
        db_keyboard = db._telegram_send.call_args.args[3]
        self.assertEqual(len(wall_keyboard), 1)
        self.assertEqual([x["callback_data"].split("|")[1] for x in wall_keyboard[0]],
                         ["publish_now", "open"])
        self.assertEqual(len(db_keyboard[0]), 1)
        self.assertEqual(db_keyboard[0][0]["text"], "💾 Добавить в БД")
        self.assertIn("|send|", db_keyboard[0][0]["callback_data"])
        self.assertEqual([x["callback_data"].split("|")[1] for x in db_keyboard[1]],
                         ["open", "cancel"])

    def test_db_quick_rooms_and_utilities_are_bound_to_current_edit(self):
        self.cb(db, f"vkdb|quick|{self.dbid}|rooms|3")
        self.assertEqual(db._DB_DRAFTS[self.dbid]["rooms"], "1")
        self.cb(db, f"vkdb|edit|{self.dbid}|rooms")
        self.cb(db, f"vkdb|quick|{self.dbid}|rooms|3", chat="99")
        self.assertEqual(db._DB_DRAFTS[self.dbid]["rooms"], "1")
        self.cb(db, f"vkdb|quick|{self.dbid}|rooms|3")
        self.assertEqual(db._DB_DRAFTS[self.dbid]["rooms"], "3")
        self.cb(db, f"vkdb|edit|{self.dbid}|utilities")
        self.cb(db, f"vkdb|quick|{self.dbid}|utilities|yes")
        self.assertEqual(db._DB_DRAFTS[self.dbid]["utilities"], "Включены")

    def test_back_clears_only_pending_edit_without_deleting_drafts(self):
        for mod, draft_id, prefix, pending, drafts in [
            (db, self.dbid, "vkdb", db._DB_PENDING_EDITS, db._DB_DRAFTS),
            (wall, self.wid, "vk", wall._PENDING_EDITS, wall._DRAFTS),
        ]:
            self.cb(mod, f"{prefix}|edit|{draft_id}|price")
            self.assertEqual(pending["42"], (draft_id, "price"))
            self.cb(mod, f"{prefix}|open|{draft_id}")
            self.assertNotIn("42", pending)
            self.assertIn(draft_id, drafts)

    def test_clear_requires_fresh_confirmation_and_keeps_old_message(self):
        self.cb(db, f"vkdb|photo_clear|{self.dbid}")
        draft = db._DB_DRAFTS[self.dbid]
        self.assertEqual(draft["photos"], ["one", "two"])
        confirm = self.buttons(db._telegram_send.call_args.args[3])[0]["callback_data"]
        self.assertLessEqual(len(confirm.encode()), 64)
        draft["photos"].append("three")
        self.cb(db, confirm)
        self.assertEqual(draft["photos"], ["one", "two", "three"])
        self.cb(db, f"vkdb|photo_clear|{self.dbid}")
        confirm = self.buttons(db._telegram_send.call_args.args[3])[0]["callback_data"]
        with patch.object(db, "_send_database_draft") as sender:
            self.cb(db, confirm)
            sender.assert_not_called()
        self.assertEqual(draft["photos"], [])
        draft["photos"].append("new")
        self.cb(db, confirm)
        self.assertEqual(draft["photos"], ["new"])

    def test_back_cancels_clear(self):
        self.cb(db, f"vkdb|photo_clear|{self.dbid}")
        confirm = self.buttons(db._telegram_send.call_args.args[3])[0]["callback_data"]
        self.cb(db, f"vkdb|open|{self.dbid}")
        self.cb(db, confirm)
        self.assertEqual(db._DB_DRAFTS[self.dbid]["photos"], ["one", "two"])

    def test_wall_quick_rooms_then_preview_without_publish(self):
        self.cb(wall, f"vk|edit|{self.wid}|rooms")
        self.cb(wall, f"vk|quick|{self.wid}|rooms|studio")
        self.assertEqual(wall._DRAFTS[self.wid]["rooms"], "Студия")
        with patch.object(wall, "_publish_draft") as publish:
            self.cb(wall, f"vk|preview|{self.wid}")
            publish.assert_not_called()
            self.cb(wall, f"vk|publish_now|{self.wid}")
            publish.assert_called_once()

    def test_long_description_ui_shortens_only_display_and_preserves_delivery(self):
        draft = db._DB_DRAFTS[self.dbid]
        original = "Описание " * 480
        draft["description"] = original
        display = db._editor_text(draft)
        self.assertIn("…", display)
        self.assertLess(len(display.encode("utf-16-le")) // 2, 4096)
        self.assertEqual(draft["description"], original)
        self.assertIn(original.strip(), db._render_database_listing(draft))

    def test_old_pause_and_send_guards_unchanged(self):
        draft = db._DB_DRAFTS[self.dbid]
        draft["status"] = "send_unknown"
        self.cb(db, f"vkdb|photo_clear|{self.dbid}")
        self.assertEqual(draft["photos"], ["one", "two"])
        with patch.object(db, "_send_database_draft") as sender:
            self.cb(db, f"vkdb|send|{self.dbid}")
            sender.assert_not_called()

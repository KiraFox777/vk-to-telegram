import unittest

from unittest.mock import Mock, patch

import app as server
import vk_database as database
import vk_workflow as wall


class WorkerApiTests(unittest.TestCase):
    def setUp(self):
        self.previous_secret = server.WORKER_SECRET
        server.WORKER_SECRET = "test-local-secret"
        self.client = server.app.test_client()

    def tearDown(self):
        server.WORKER_SECRET = self.previous_secret

    def test_one_action_menu_keeps_independent_drafts(self):
        result = {"url": "https://example.test/1", "title": "Квартира"}
        with (
            patch.object(database, "_DB_DRAFTS", {}),
            patch.object(wall, "_DRAFTS", {}),
            patch.object(server.requests, "post") as send,
        ):
            server.send_listing_actions("test", "42", result)
            send.assert_called_once()
            payload = send.call_args.kwargs["json"]
            self.assertEqual(payload["text"], "✅ Объявление готово")
            keyboard = payload["reply_markup"]["inline_keyboard"]
            self.assertEqual([len(row) for row in keyboard], [2, 2])
            self.assertEqual([b["text"] for b in keyboard[0]], ["✏️ Изменить пост", "🚀 На стену VK"])
            self.assertEqual(keyboard[1][1]["text"], "💾 Добавить в БД")
            dbid = next(iter(database._DB_DRAFTS))
            wallid = next(iter(wall._DRAFTS))
            self.assertEqual(
                [button["callback_data"] for row in keyboard for button in row],
                [f"vk|open|{wallid}", f"vk|publish_now|{wallid}", f"vkdb|open|{dbid}", f"vkdb|send|{dbid}"],
            )

    def test_combined_menu_keeps_wall_available_when_db_send_unknown(self):
        result = {"url": "https://example.test/1", "title": "Квартира"}
        with (
            patch.object(database, "_DB_DRAFTS", {}),
            patch.object(wall, "_DRAFTS", {}),
            patch.object(server.requests, "post") as send,
        ):
            dbid = database._create_database_draft("42", result)
            database._DB_DRAFTS[dbid]["status"] = "send_unknown"
            server.send_listing_actions("test", "42", result)
            send.assert_called_once()
            payload = send.call_args.kwargs["json"]
            self.assertIn("ручной проверки", payload["text"])
            self.assertEqual(set(database._DB_DRAFTS), {dbid})
            keyboard = payload["reply_markup"]["inline_keyboard"]
            self.assertTrue(all(b["callback_data"].startswith("vk|") for row in keyboard for b in row))

    def test_combined_menu_still_offers_db_when_wall_preparation_fails(self):
        result = {"url": "https://example.test/1", "title": "Квартира"}
        with (
            patch.object(database, "_DB_DRAFTS", {}),
            patch.object(server, "prepare_combined_wall_action", side_effect=ValueError("test")),
            patch.object(server.requests, "post") as send,
        ):
            server.send_listing_actions("test", "42", result)
            send.assert_called_once()
            payload = send.call_args.kwargs["json"]
            self.assertIn("Не удалось подготовить пост", payload["text"])
            keyboard = payload["reply_markup"]["inline_keyboard"]
            self.assertTrue(all(b["callback_data"].startswith("vkdb|") for row in keyboard for b in row))

    def test_main_editor_updates_same_control_message_and_wall_uses_latest_values(self):
        result = {"url": "https://example.test/1", "title": "Квартира",
                  "price": "15000", "photos": ["old"]}
        reply = Mock(ok=True, status_code=200)
        reply.json.return_value = {"ok": True, "result": {"message_id": 321}}
        with (
            patch.object(database, "_DB_DRAFTS", {}),
            patch.object(database, "_DB_PENDING_EDITS", {}),
            patch.object(wall, "_DRAFTS", {}),
            patch.object(wall, "_PENDING_EDITS", {}),
            patch.object(server.requests, "post", return_value=reply) as send,
            patch.object(wall, "_publish_draft") as publish,
        ):
            server.send_listing_actions("test", "42", result)
            dbid = next(iter(database._DB_DRAFTS))
            wallid = next(iter(wall._DRAFTS))
            message = {"chat": {"id": "42"}, "message_id": 321}
            database.handle_vkdb_callback({"data": f"vkdb|open|{dbid}", "message": message}, "test")
            database.handle_vkdb_callback({"data": f"vkdb|edit|{dbid}|price", "message": message}, "test")
            database.handle_vkdb_message("42", "18000", "test")
            database._DB_DRAFTS[dbid]["photos"] = ["new"]
            database.handle_vkdb_callback({"data": f"vkdb|menu|{dbid}", "message": message}, "test")
            wall.handle_vk_callback({"data": f"vk|preview|{wallid}", "message": message}, "test")
            self.assertEqual(wall._DRAFTS[wallid]["price"], "18000")
            self.assertEqual(wall._DRAFTS[wallid]["photos"], ["new"])
            publish.assert_not_called()
            wall.handle_vk_callback({"data": f"vk|publish_now|{wallid}", "message": message}, "test")
            publish.assert_called_once()
            self.assertTrue(send.call_args_list[0].args[0].endswith("/sendMessage"))
            self.assertTrue(all(call.args[0].endswith("/editMessageText")
                                for call in send.call_args_list[1:]))
            self.assertTrue(all(call.kwargs["json"]["message_id"] == 321
                                for call in send.call_args_list[1:]))

    def test_combined_menu_repeat_keeps_warning_and_direct_db_callback(self):
        result = {"url": "https://example.test/1", "title": "Квартира"}
        with (
            patch.object(database, "_DB_DRAFTS", {}),
            patch.object(wall, "_DRAFTS", {}),
            patch.object(server.requests, "post") as send,
        ):
            old_id = database._create_database_draft("42", result)
            database._DB_DRAFTS[old_id]["status"] = "sent"
            server.send_listing_actions("test", "42", result)
            payload = send.call_args.kwargs["json"]
            self.assertIn("Старая запись останется", payload["text"])
            db_button = payload["reply_markup"]["inline_keyboard"][1][1]
            self.assertEqual(db_button["text"], "🔁 Повторно в БД")
            fresh_id = db_button["callback_data"].split("|")[2]
            self.assertNotEqual(fresh_id, old_id)
            self.assertEqual(database._DB_DRAFTS[fresh_id]["repeat_of"], old_id)

    def test_wall_direct_publish_uses_edits_and_rejects_double_tap(self):
        with (
            patch.object(database, "_DB_DRAFTS", {}),
            patch.object(wall, "_DRAFTS", {}),
            patch.object(server.requests, "post") as send,
            patch.object(wall, "_publish_draft") as publish,
            patch.object(wall, "_send_message"),
        ):
            server.send_listing_actions("test", "42", {"price": "12000", "photos": ["old"]})
            rows = send.call_args.kwargs["json"]["reply_markup"]["inline_keyboard"]
            draft = next(iter(database._DB_DRAFTS.values()))
            draft.update(price="15000", photos=["new"])
            click = {"data": rows[0][1]["callback_data"], "message": {"chat": {"id": "42"}}}
            wall.handle_vk_callback(click, "test")
            wall.handle_vk_callback(click, "test")
            publish.assert_called_once()
            self.assertEqual(publish.call_args.args[-1]["price"], "15000")
            self.assertEqual(publish.call_args.args[-1]["photos"], ["new"])

    def test_all_worker_routes_reject_invalid_secret(self):
        routes = [
            ("POST", "/worker/claim", None),
            ("POST", "/worker/complete/test-job", {"result": {}}),
            ("POST", "/worker/fail/test-job", {"error": "test"}),
            ("GET", "/worker/status/test-job", None),
            ("POST", "/worker/enqueue", {
                "url": "https://www.avito.ru/item/123",
                "chat_id": 42,
            }),
        ]

        for method, path, payload in routes:
            for headers in (
                {},
                {"X-Local-Secret": "wrong-secret"},
            ):
                with self.subTest(method=method, path=path, headers=headers):
                    response = self.client.open(
                        path,
                        method=method,
                        headers=headers,
                        json=payload,
                    )
                    self.assertEqual(response.status_code, 401)

    def test_claim_accepts_correct_secret(self):
        with patch.object(server, "claim", return_value=None):
            response = self.client.post(
                "/worker/claim",
                headers={"X-Local-Secret": "test-local-secret"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["status"], "ok")

    def test_status_returns_404_for_unknown_job(self):
        response = self.client.get(
            "/worker/status/not-a-real-job",
            headers={"X-Local-Secret": "test-local-secret"},
        )
        self.assertEqual(response.status_code, 404)

    def test_complete_returns_404_for_unknown_job(self):
        response = self.client.post(
            "/worker/complete/not-a-real-job",
            headers={"X-Local-Secret": "test-local-secret"},
            json={"result": {}},
        )
        self.assertEqual(response.status_code, 404)

    def test_fail_returns_404_for_unknown_job(self):
        with (
            patch.object(server, "get_job", return_value=None),
            patch.object(server, "fail") as fail_mock,
        ):
            response = self.client.post(
                "/worker/fail/missing-job",
                headers={"X-Local-Secret": "test-local-secret"},
                json={"error": "test"},
            )

        self.assertEqual(response.status_code, 404)
        fail_mock.assert_not_called()

    def test_fail_returns_409_when_job_state_rejects_transition(self):
        job = {"id": "test-job", "status": "sending"}
        with (
            patch.object(server, "get_job", return_value=job),
            patch.object(server, "fail", return_value=False) as fail_mock,
        ):
            response = self.client.post(
                "/worker/fail/test-job",
                headers={"X-Local-Secret": "test-local-secret"},
                json={"error": "delivery uncertain"},
            )

        self.assertEqual(response.status_code, 409)
        fail_mock.assert_called_once_with("test-job", "delivery uncertain")

    def test_fail_returns_200_when_job_is_marked_failed(self):
        job = {"id": "test-job", "status": "processing"}
        with (
            patch.object(server, "get_job", return_value=job),
            patch.object(server, "fail", return_value=True) as fail_mock,
        ):
            response = self.client.post(
                "/worker/fail/test-job",
                headers={"X-Local-Secret": "test-local-secret"},
                json={"error": "parser failed"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["status"], "ok")
        fail_mock.assert_called_once_with("test-job", "parser failed")

    def test_enqueue_accepts_avito_and_cian_urls(self):
        valid_urls = [
            "https://www.avito.ru/item/123",
            "https://www.cian.ru/rent/flat/123/",
        ]

        for url in valid_urls:
            with self.subTest(url=url):
                with patch.object(
                    server,
                    "enqueue",
                    return_value="test-job-id",
                ) as enqueue_mock:
                    response = self.client.post(
                        "/worker/enqueue",
                        headers={"X-Local-Secret": "test-local-secret"},
                        json={"url": url, "chat_id": 42},
                    )

                self.assertEqual(response.status_code, 202)
                self.assertEqual(
                    response.get_json()["job_id"],
                    "test-job-id",
                )
                enqueue_mock.assert_called_once_with(url, 42)

    def test_enqueue_rejects_unsupported_urls(self):
        invalid_urls = [
            "http://www.avito.ru/item/123",
            "https://fake-avito.ru/item/123",
            "https://cian.ru.example.com/rent/flat/123/",
            "https://example.com/listing/123",
            "https://user:pass@www.avito.ru/item/123",
        ]

        for url in invalid_urls:
            with self.subTest(url=url):
                with patch.object(server, "enqueue") as enqueue_mock:
                    response = self.client.post(
                        "/worker/enqueue",
                        headers={"X-Local-Secret": "test-local-secret"},
                        json={"url": url, "chat_id": 42},
                    )

                self.assertEqual(response.status_code, 400)
                enqueue_mock.assert_not_called()

    def test_enqueue_rejects_missing_chat_id(self):
        with patch.object(server, "enqueue") as enqueue_mock:
            response = self.client.post(
                "/worker/enqueue",
                headers={"X-Local-Secret": "test-local-secret"},
                json={"url": "https://www.avito.ru/item/123"},
            )

        self.assertEqual(response.status_code, 400)
        enqueue_mock.assert_not_called()


    def test_complete_success_with_vk_actions(self):
        job = {
            "id": "test-job",
            "url": "https://www.avito.ru/item/123",
            "chat_id": "42",
        }

        telegram_response = Mock(
            ok=True,
            status_code=200,
            text="OK",
        )
        telegram_response.json.return_value = {"ok": True}

        vk_response = Mock(ok=True, status_code=200, text="OK")

        with (
            patch.object(server, "get_job", return_value=job),
            patch.object(server, "begin_send", return_value=True),
            patch.object(server, "complete") as complete_mock,
            patch.object(server.requests, "post", return_value=telegram_response),
            patch.object(server, "send_listing_actions", return_value=vk_response) as prepare_mock,
            patch.object(server, "WORKER_VK_ACTIONS_ENABLED", True),
        ):
            response = self.client.post(
                "/worker/complete/test-job",
                headers={"X-Local-Secret": "test-local-secret"},
                json={"result": {"title": "Test listing", "source": "avito"}},
            )

        self.assertEqual(response.status_code, 200)
        complete_mock.assert_called_once_with("test-job", {"sent": True})
        prepare_mock.assert_called_once()

    def test_diagnostic_complete_does_not_trigger_vk_actions(self):
        job = {
            "id": "test-job",
            "url": "https://www.cian.ru/rent/flat/123/",
            "chat_id": "42",
        }

        telegram_response = Mock(
            ok=True,
            status_code=200,
            text="OK",
        )
        telegram_response.json.return_value = {"ok": True}

        with (
            patch.object(server, "get_job", return_value=job),
            patch.object(server, "begin_send", return_value=True),
            patch.object(server, "complete") as complete_mock,
            patch.object(server.requests, "post", return_value=telegram_response),
            patch.object(server, "send_listing_actions") as prepare_mock,
        ):
            response = self.client.post(
                "/worker/complete/test-job",
                headers={"X-Local-Secret": "test-local-secret"},
                json={
                    "result": {
                        "diagnostic_only": True,
                        "reason": "Test diagnostic",
                    }
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["diagnostic"])
        complete_mock.assert_called_once_with(
            "test-job",
            {"sent": True, "diagnostic": True},
        )
        prepare_mock.assert_not_called()

    def test_complete_telegram_failure_does_not_mark_job_done(self):
        job = {
            "id": "test-job",
            "url": "https://www.avito.ru/item/123",
            "chat_id": "42",
        }

        telegram_response = Mock(
            ok=False,
            status_code=500,
            text="Test error",
        )
        telegram_response.json.return_value = {"ok": False}

        with (
            patch.object(server, "get_job", return_value=job),
            patch.object(server, "begin_send", return_value=True),
            patch.object(server, "complete") as complete_mock,
            patch.object(server, "release_send") as release_send_mock,
            patch.object(server.requests, "post", return_value=telegram_response),
            patch.object(server, "send_listing_actions") as prepare_mock,
        ):
            response = self.client.post(
                "/worker/complete/test-job",
                headers={"X-Local-Secret": "test-local-secret"},
                json={"result": {"title": "Test listing"}},
            )

        self.assertEqual(response.status_code, 502)
        release_send_mock.assert_called_once_with("test-job")
        complete_mock.assert_not_called()
        prepare_mock.assert_not_called()

    def test_diagnostic_telegram_rejection_releases_send_reservation(self):
        job = {
            "id": "test-job",
            "url": "https://www.cian.ru/rent/flat/123/",
            "chat_id": "42",
        }

        telegram_response = Mock(
            ok=False,
            status_code=500,
            text="Diagnostic test error",
        )
        telegram_response.json.return_value = {"ok": False}

        with (
            patch.object(server, "get_job", return_value=job),
            patch.object(server, "begin_send", return_value=True),
            patch.object(server, "release_send") as release_send_mock,
            patch.object(server, "complete") as complete_mock,
            patch.object(server.requests, "post", return_value=telegram_response),
        ):
            response = self.client.post(
                "/worker/complete/test-job",
                headers={"X-Local-Secret": "test-local-secret"},
                json={
                    "result": {
                        "diagnostic_only": True,
                        "reason": "Test diagnostic",
                    }
                },
            )

        self.assertEqual(response.status_code, 502)
        release_send_mock.assert_called_once_with("test-job")
        complete_mock.assert_not_called()

    def test_telegram_timeout_keeps_send_reservation(self):
        job = {
            "id": "test-job",
            "url": "https://www.avito.ru/item/123",
            "chat_id": "42",
        }

        with (
            patch.object(server, "get_job", return_value=job),
            patch.object(server, "begin_send", return_value=True),
            patch.object(server, "release_send") as release_send_mock,
            patch.object(server, "complete") as complete_mock,
            patch.object(
                server.requests,
                "post",
                side_effect=server.requests.Timeout("Telegram timeout"),
            ),
        ):
            response = self.client.post(
                "/worker/complete/test-job",
                headers={"X-Local-Secret": "test-local-secret"},
                json={"result": {"title": "Test listing"}},
            )

        self.assertEqual(response.status_code, 500)
        release_send_mock.assert_not_called()
        complete_mock.assert_not_called()

    def test_complete_with_vk_actions_disabled(self):
        job = {"id": "test-job", "url": "https://www.cian.ru/rent/flat/123/", "chat_id": "42"}
        telegram_response = Mock(ok=True, status_code=200, text="OK")
        telegram_response.json.return_value = {"ok": True}
        with (
            patch.object(server, "get_job", return_value=job),
            patch.object(server, "begin_send", return_value=True),
            patch.object(server, "complete") as complete_mock,
            patch.object(server.requests, "post", return_value=telegram_response),
            patch.object(server, "send_listing_actions") as prepare_mock,
            patch.object(server, "WORKER_VK_ACTIONS_ENABLED", False),
        ):
            response = self.client.post(
                "/worker/complete/test-job",
                headers={"X-Local-Secret": "test-local-secret"},
                json={"result": {"title": "Test listing", "source": "cian"}},
            )
        self.assertEqual(response.status_code, 200)
        complete_mock.assert_called_once_with("test-job", {"sent": True})
        prepare_mock.assert_not_called()

    def test_complete_rejects_duplicate_before_telegram_send(self):
        job = {
            "id": "test-job",
            "url": "https://www.avito.ru/item/123",
            "chat_id": "42",
        }

        with (
            patch.object(server, "get_job", return_value=job),
            patch.object(server, "begin_send", return_value=False),
            patch.object(server.requests, "post") as telegram_mock,
        ):
            response = self.client.post(
                "/worker/complete/test-job",
                headers={"X-Local-Secret": "test-local-secret"},
                json={"result": {"title": "Test listing"}},
            )

        self.assertEqual(response.status_code, 409)
        telegram_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()

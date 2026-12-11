import unittest

from unittest.mock import Mock, patch

import app as server


def test_telegram_post_state_disables_redirects_and_quarantines_3xx():
    response = Mock(ok=True, status_code=307)
    response.json.return_value = {"ok": True}

    with patch.object(server.requests, "post", return_value=response) as post:
        state, actual = server._telegram_post_state(
            "https://api.telegram.org/botTEST/sendMessage",
            json={"chat_id": 1, "text": "test"},
            timeout=10,
        )

    assert state is None
    assert actual is response
    assert post.call_args.kwargs["allow_redirects"] is False


class WorkerApiTests(unittest.TestCase):
    def test_vk_actions_default_off_for_team_queue_with_explicit_opt_in(self):
        self.assertFalse(server._worker_vk_actions_enabled(True, None))
        self.assertTrue(server._worker_vk_actions_enabled(False, None))
        self.assertTrue(server._worker_vk_actions_enabled(True, "true"))

    def setUp(self):
        self.previous_secret = server.WORKER_SECRET
        server.WORKER_SECRET = "test-local-secret"
        self.client = server.app.test_client()

    def tearDown(self):
        server.WORKER_SECRET = self.previous_secret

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

    def test_worker_authorization_uses_constant_time_comparison(self):
        with (
            patch.object(server.hmac, "compare_digest", return_value=True) as compare,
            server.app.test_request_context(
                headers={"X-Local-Secret": "test-local-secret"}
            ),
        ):
            self.assertTrue(server.worker_authorized())

        compare.assert_called_once_with(
            b"test-local-secret",
            b"test-local-secret",
        )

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
            patch.object(server, "send_prepare_message", return_value=vk_response) as prepare_mock,
            patch.object(server, "send_database_prepare_message", return_value=vk_response) as database_mock,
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
        database_mock.assert_called_once()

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
            patch.object(server, "send_prepare_message") as prepare_mock,
            patch.object(server, "send_database_prepare_message") as database_mock,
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
        database_mock.assert_not_called()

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
            patch.object(server, "send_prepare_message") as prepare_mock,
            patch.object(server, "send_database_prepare_message") as database_mock,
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
        database_mock.assert_not_called()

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

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["delivery_state"], "unknown")
        release_send_mock.assert_not_called()
        complete_mock.assert_called_once_with(
            "test-job",
            {"sent": None, "delivery_state": "unknown"},
        )

    def test_complete_with_vk_actions_disabled(self):
        job = {"id": "test-job", "url": "https://www.cian.ru/rent/flat/123/", "chat_id": "42"}
        telegram_response = Mock(ok=True, status_code=200, text="OK")
        telegram_response.json.return_value = {"ok": True}
        with (
            patch.object(server, "get_job", return_value=job),
            patch.object(server, "begin_send", return_value=True),
            patch.object(server, "complete") as complete_mock,
            patch.object(server.requests, "post", return_value=telegram_response),
            patch.object(server, "send_prepare_message") as prepare_mock,
            patch.object(server, "send_database_prepare_message") as database_mock,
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
        database_mock.assert_not_called()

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



    def test_complete_media_read_timeout_marks_unknown_without_retry(self):
        job = {
            "id": "test-job",
            "url": "https://www.avito.ru/item/123",
            "chat_id": "42",
        }

        with (
            patch.object(server, "get_job", return_value=job),
            patch.object(server, "begin_send", return_value=True),
            patch.object(server, "complete") as complete_mock,
            patch.object(server, "release_send") as release_mock,
            patch.object(
                server.requests,
                "post",
                side_effect=server.requests.ReadTimeout("Telegram response timed out"),
            ) as telegram_mock,
            patch.object(server, "WORKER_VK_ACTIONS_ENABLED", False),
        ):
            response = self.client.post(
                "/worker/complete/test-job",
                headers={"X-Local-Secret": "test-local-secret"},
                json={
                    "result": {
                        "title": "Test listing",
                        "source": "avito",
                        "photos": ["aW1hZ2U="],
                    }
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["delivery_state"], "unknown")
        complete_mock.assert_called_once_with(
            "test-job",
            {"sent": None, "delivery_state": "unknown"},
        )
        release_mock.assert_not_called()
        telegram_mock.assert_called_once()
        self.assertTrue(telegram_mock.call_args.args[0].endswith("/sendPhoto"))

    def test_complete_media_connect_timeout_allows_one_safe_text_fallback(self):
        job = {
            "id": "test-job",
            "url": "https://www.avito.ru/item/123",
            "chat_id": "42",
        }
        accepted = Mock(ok=True, status_code=200, text="OK")
        accepted.json.return_value = {"ok": True}

        with (
            patch.object(server, "get_job", return_value=job),
            patch.object(server, "begin_send", return_value=True),
            patch.object(server, "complete") as complete_mock,
            patch.object(server, "release_send") as release_mock,
            patch.object(
                server.requests,
                "post",
                side_effect=[
                    server.requests.ConnectTimeout("connection not established"),
                    accepted,
                ],
            ) as telegram_mock,
            patch.object(server, "WORKER_VK_ACTIONS_ENABLED", False),
        ):
            response = self.client.post(
                "/worker/complete/test-job",
                headers={"X-Local-Secret": "test-local-secret"},
                json={
                    "result": {
                        "title": "Test listing",
                        "source": "avito",
                        "photos": ["aW1hZ2U="],
                    }
                },
            )

        self.assertEqual(response.status_code, 200)
        complete_mock.assert_called_once_with("test-job", {"sent": True})
        release_mock.assert_not_called()
        self.assertEqual(telegram_mock.call_count, 2)
        self.assertTrue(telegram_mock.call_args_list[0].args[0].endswith("/sendPhoto"))
        self.assertTrue(telegram_mock.call_args_list[1].args[0].endswith("/sendMessage"))


    def test_complete_media_confirmed_rejection_falls_back_to_text_once(self):
        job = {
            "id": "test-job",
            "url": "https://www.avito.ru/item/123",
            "chat_id": "42",
        }
        rejected = Mock(ok=False, status_code=400, text="rejected")
        rejected.json.return_value = {"ok": False}
        accepted = Mock(ok=True, status_code=200, text="OK")
        accepted.json.return_value = {"ok": True}

        with (
            patch.object(server, "get_job", return_value=job),
            patch.object(server, "begin_send", return_value=True),
            patch.object(server, "complete") as complete_mock,
            patch.object(server, "release_send") as release_mock,
            patch.object(
                server.requests,
                "post",
                side_effect=[rejected, accepted],
            ) as telegram_mock,
            patch.object(server, "WORKER_VK_ACTIONS_ENABLED", False),
        ):
            response = self.client.post(
                "/worker/complete/test-job",
                headers={"X-Local-Secret": "test-local-secret"},
                json={
                    "result": {
                        "title": "Test listing",
                        "source": "avito",
                        "photos": ["aW1hZ2U="],
                    }
                },
            )

        self.assertEqual(response.status_code, 200)
        complete_mock.assert_called_once_with("test-job", {"sent": True})
        release_mock.assert_not_called()
        self.assertEqual(telegram_mock.call_count, 2)
        self.assertTrue(telegram_mock.call_args_list[0].args[0].endswith("/sendPhoto"))
        self.assertTrue(telegram_mock.call_args_list[1].args[0].endswith("/sendMessage"))

if __name__ == "__main__":
    unittest.main()

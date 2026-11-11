import unittest

from worker_config import PRODUCTION_RENDER_URL, resolve_render_url


class WorkerConfigTests(unittest.TestCase):
    def test_missing_server_url_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "RENDER_SERVICE_URL"):
            resolve_render_url({})

    def test_local_http_is_allowed(self):
        self.assertEqual(
            resolve_render_url({"RENDER_SERVICE_URL": "http://127.0.0.1:5000"}),
            "http://127.0.0.1:5000",
        )

    def test_remote_http_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            resolve_render_url({"RENDER_SERVICE_URL": "http://staging.example.com"})

    def test_production_is_blocked_without_explicit_opt_in(self):
        with self.assertRaisesRegex(ValueError, "production"):
            resolve_render_url({"RENDER_SERVICE_URL": PRODUCTION_RENDER_URL})

    def test_production_requires_explicit_opt_in(self):
        self.assertEqual(
            resolve_render_url({
                "RENDER_SERVICE_URL": PRODUCTION_RENDER_URL,
                "ALLOW_PRODUCTION_WORKER": "true",
            }),
            PRODUCTION_RENDER_URL,
        )

    def test_credentials_and_query_are_rejected(self):
        for url in (
            "https://user:pass@staging.example.com",
            "https://staging.example.com?token=secret",
            "https://staging.example.com#fragment",
        ):
            with self.subTest(url=url):
                with self.assertRaises(ValueError):
                    resolve_render_url({"RENDER_SERVICE_URL": url})


if __name__ == "__main__":
    unittest.main()

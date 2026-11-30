import unittest

from worker_config import (
    PRODUCTION_RENDER_URL, STAGING_RENDER_URL, STAGING_AVITO_PROFILE,
    STAGING_CIAN_PROFILE, STAGING_CIAN_CDP_URL, resolve_render_url,
    validate_worker_environment,
)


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


    def staging_environment(self):
        return {
            "WORKER_ENVIRONMENT": "staging",
            "RENDER_SERVICE_URL": STAGING_RENDER_URL,
            "LOCAL_SERVER_SECRET": "staging-only-test-secret",
            "TEAM_BOT_QUEUE_ENABLED": "true",
            "TEAM_BOT_WORKER_ID": "local-listing-worker-staging",
            "AVITO_CHROME_USER_DATA_DIR": STAGING_AVITO_PROFILE,
            "CIAN_CHROME_USER_DATA_DIR": STAGING_CIAN_PROFILE,
            "CIAN_CDP_URL": STAGING_CIAN_CDP_URL,
            "ALLOW_PRODUCTION_WORKER": "false",
        }

    def test_staging_configuration_accepts_only_the_isolated_contour(self):
        self.assertEqual(validate_worker_environment(self.staging_environment()), "staging")

    def test_staging_rejects_production_render_url(self):
        env = self.staging_environment()
        env["RENDER_SERVICE_URL"] = PRODUCTION_RENDER_URL
        with self.assertRaisesRegex(ValueError, "vk-to-telegram-test"):
            validate_worker_environment(env)

    def test_staging_requires_postgres_team_queue(self):
        env = self.staging_environment()
        env["TEAM_BOT_QUEUE_ENABLED"] = "false"
        with self.assertRaisesRegex(ValueError, "TEAM_BOT_QUEUE_ENABLED"):
            validate_worker_environment(env)

    def test_staging_requires_its_own_secret_and_worker_id(self):
        for key in ("LOCAL_SERVER_SECRET", "TEAM_BOT_WORKER_ID"):
            env = self.staging_environment()
            env[key] = ""
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_worker_environment(env)
        env = self.staging_environment()
        env["LOCAL_SERVER_SECRET"] = "REPLACE_WITH_A_DISTINCT_STAGING_SECRET"
        with self.assertRaisesRegex(ValueError, "non-placeholder"):
            validate_worker_environment(env)

    def test_staging_rejects_production_or_shared_chrome_profiles(self):
        env = self.staging_environment()
        env["AVITO_CHROME_USER_DATA_DIR"] = r"D:\БОТ\AvitoParserProfile"
        with self.assertRaisesRegex(ValueError, "production"):
            validate_worker_environment(env)
        env = self.staging_environment()
        env["CIAN_CHROME_USER_DATA_DIR"] = env["AVITO_CHROME_USER_DATA_DIR"]
        with self.assertRaisesRegex(ValueError, "different Chrome profiles"):
            validate_worker_environment(env)

    def test_staging_requires_loopback_cian_cdp_port_9224(self):
        env = self.staging_environment()
        env["CIAN_CDP_URL"] = "http://0.0.0.0:9224"
        with self.assertRaisesRegex(ValueError, "loopback"):
            validate_worker_environment(env)
        env["CIAN_CDP_URL"] = "http://127.0.0.1:9223"
        with self.assertRaisesRegex(ValueError, "port 9224"):
            validate_worker_environment(env)

    def test_unknown_worker_environment_is_rejected(self):
        env = self.staging_environment()
        env["WORKER_ENVIRONMENT"] = "production-ish"
        with self.assertRaisesRegex(ValueError, "production or staging"):
            validate_worker_environment(env)


if __name__ == "__main__":
    unittest.main()

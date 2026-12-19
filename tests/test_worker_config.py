from pathlib import Path
import traceback
import unittest

from worker_config import (
    PRODUCTION_AVITO_PROFILE, PRODUCTION_RENDER_URL, STAGING_RENDER_URL,
    STAGING_ACCEPTANCE_RENDER_URL,
    STAGING_AVITO_PROFILE, STAGING_CIAN_PROFILE, STAGING_CIAN_CDP_URL,
    resolve_avito_chrome_profile, resolve_render_url,
    resolve_database_environment, validate_staging_database_url,
    connect_staging_database,
    validate_worker_environment,
)

STAGING_DATABASE_URL = (
    "postgresql://test-user:fake-password@"
    "proba-postgres-test-proba-project.g.aivencloud.com:27922/"
    "defaultdb?sslmode=require"
)


class WorkerConfigTests(unittest.TestCase):
    def test_staging_connection_driver_errors_never_expose_database_url(self):
        def failing_connect(database_url, **kwargs):
            raise RuntimeError(f"driver error for {database_url}")

        with self.assertRaises(RuntimeError) as raised:
            connect_staging_database(
                STAGING_DATABASE_URL,
                connect_fn=failing_connect,
            )

        self.assertIn("Staging PostgreSQL connection failed (RuntimeError)", str(raised.exception))
        self.assertNotIn(STAGING_DATABASE_URL, str(raised.exception))
        self.assertNotIn("fake-password", str(raised.exception))
        formatted = "".join(traceback.format_exception(raised.exception))
        self.assertNotIn(STAGING_DATABASE_URL, formatted)
        self.assertNotIn("fake-password", formatted)
        self.assertIsNone(raised.exception.__cause__)
        self.assertTrue(raised.exception.__suppress_context__)

    def test_confirmed_render_service_ids_resolve_environment(self):
        self.assertEqual(
            resolve_database_environment({
                "RENDER": "true",
                "RENDER_SERVICE_ID": "srv-dc7loojm8hqs738499bg",
            }),
            "staging",
        )
        self.assertEqual(
            resolve_database_environment({
                "RENDER": "true",
                "RENDER_SERVICE_ID": "srv-dcc5cr6q1p3s738efk3g",
            }),
            "staging",
        )
        self.assertEqual(
            resolve_database_environment({
                "RENDER": "true",
                "RENDER_SERVICE_ID": "srv-d90ja4btqb8s73ft58a0",
            }),
            "production",
        )

    def test_oregon_render_service_id_is_rejected(self):
        """Regression test: Oregon service ID must not be accepted as staging."""
        for env in (
            {"RENDER": "true", "RENDER_SERVICE_ID": "srv-dbv15mgm7kps739u5lh0"},
            {"RENDER_SERVICE_ID": "srv-dbv15mgm7kps739u5lh0"},
        ):
            with self.subTest(env=env), self.assertRaises(ValueError):
                resolve_database_environment(env)

    def test_acceptance_render_url_is_allowed_only_for_acceptance_service(self):
        self.assertEqual(
            resolve_render_url({
                "RENDER": "true",
                "RENDER_SERVICE_ID": "srv-dcc5cr6q1p3s738efk3g",
                "RENDER_SERVICE_URL": STAGING_ACCEPTANCE_RENDER_URL,
            }),
            STAGING_ACCEPTANCE_RENDER_URL,
        )
        with self.assertRaisesRegex(ValueError, "exact service identity"):
            resolve_render_url({
                "RENDER": "true",
                "RENDER_SERVICE_ID": "srv-dcc5cr6q1p3s738efk3g",
                "RENDER_SERVICE_URL": STAGING_RENDER_URL,
            })
        with self.assertRaisesRegex(ValueError, "exact service identity"):
            resolve_render_url({
                "RENDER": "true",
                "RENDER_SERVICE_ID": "srv-dc7loojm8hqs738499bg",
                "RENDER_SERVICE_URL": STAGING_ACCEPTANCE_RENDER_URL,
            })

    def test_missing_local_environment_markers_fail_closed(self):
        with self.assertRaisesRegex(ValueError, "WORKER_ENVIRONMENT is required"):
            resolve_database_environment({})

    def test_unknown_local_environment_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "production or staging"):
            resolve_database_environment({"WORKER_ENVIRONMENT": "qa"})

    def test_unknown_or_unidentified_render_service_fails_closed(self):
        for env in (
            {"RENDER": "true", "RENDER_SERVICE_ID": "srv-unknown"},
            {"RENDER": "true"},
            {"RENDER_SERVICE_ID": ""},
        ):
            with self.subTest(env=env), self.assertRaises(ValueError):
                resolve_database_environment(env)

    def test_render_service_and_worker_environment_must_agree(self):
        for service_id, worker_environment in (
            ("srv-dc7loojm8hqs738499bg", "production"),
            ("srv-dcc5cr6q1p3s738efk3g", "production"),
            ("srv-d90ja4btqb8s73ft58a0", "staging"),
        ):
            with self.subTest(service_id=service_id):
                with self.assertRaisesRegex(ValueError, "conflicts"):
                    resolve_database_environment({
                        "RENDER_SERVICE_ID": service_id,
                        "WORKER_ENVIRONMENT": worker_environment,
                    })

    def test_local_staging_launcher_marker_resolves_staging(self):
        self.assertEqual(
            resolve_database_environment({"WORKER_ENVIRONMENT": "staging"}),
            "staging",
        )

    def test_avito_profile_resolution_uses_isolated_staging_profile(self):
        self.assertEqual(
            resolve_avito_chrome_profile({"WORKER_ENVIRONMENT": "staging"}),
            STAGING_AVITO_PROFILE,
        )
        with self.assertRaisesRegex(ValueError, "isolated staging path"):
            resolve_avito_chrome_profile({
                "WORKER_ENVIRONMENT": "staging",
                "AVITO_CHROME_USER_DATA_DIR": PRODUCTION_AVITO_PROFILE,
            })

    def test_avito_profile_resolution_preserves_known_production_behavior(self):
        self.assertEqual(
            resolve_avito_chrome_profile({
                "RENDER": "true",
                "RENDER_SERVICE_ID": "srv-d90ja4btqb8s73ft58a0",
            }),
            PRODUCTION_AVITO_PROFILE,
        )
        self.assertEqual(
            resolve_avito_chrome_profile({
                "WORKER_ENVIRONMENT": "production",
                "AVITO_CHROME_USER_DATA_DIR": r"D:\Custom\ProductionProfile",
            }),
            r"D:\Custom\ProductionProfile",
        )

    def test_avito_profile_resolution_fails_closed_for_unknown_environment(self):
        for env in ({}, {"WORKER_ENVIRONMENT": "qa"}):
            with self.subTest(env=env), self.assertRaises(ValueError):
                resolve_avito_chrome_profile(env)

    def test_missing_server_url_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "RENDER_SERVICE_URL"):
            resolve_render_url({})

    def test_local_http_is_allowed(self):
        self.assertEqual(
            resolve_render_url({
                "RENDER_SERVICE_URL": "http://127.0.0.1:5000",
                "WORKER_ENVIRONMENT": "production",
            }),
            "http://127.0.0.1:5000",
        )

    def test_remote_http_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "HTTPS"):
            resolve_render_url({"RENDER_SERVICE_URL": "http://staging.example.com"})

    def test_production_is_blocked_without_explicit_opt_in(self):
        with self.assertRaisesRegex(ValueError, "production"):
            resolve_render_url({
                "RENDER_SERVICE_URL": PRODUCTION_RENDER_URL,
                "WORKER_ENVIRONMENT": "production",
            })

    def test_production_requires_explicit_opt_in(self):
        self.assertEqual(
            resolve_render_url({
                "RENDER_SERVICE_URL": PRODUCTION_RENDER_URL,
                "WORKER_ENVIRONMENT": "production",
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
            "RENDER_SERVICE_URL": STAGING_ACCEPTANCE_RENDER_URL,
            "LOCAL_SERVER_SECRET": "staging-only-test-secret",
            "TEAM_BOT_QUEUE_ENABLED": "true",
            "TEAM_BOT_WEBHOOK_OWNER_SERVICE_ID": "srv-dcc5cr6q1p3s738efk3g",
            "TEAM_BOT_WORKER_ID": "local-listing-worker-staging",
            "AVITO_CHROME_USER_DATA_DIR": STAGING_AVITO_PROFILE,
            "CIAN_CHROME_USER_DATA_DIR": STAGING_CIAN_PROFILE,
            "CIAN_CDP_URL": STAGING_CIAN_CDP_URL,
            "DATABASE_URL": STAGING_DATABASE_URL,
            "ALLOW_PRODUCTION_WORKER": "false",
        }

    def test_staging_configuration_accepts_only_the_isolated_contour(self):
        self.assertEqual(validate_worker_environment(self.staging_environment()), "staging")

    def test_local_media_uploader_requires_spool_and_team_queue(self):
        env = self.staging_environment()
        env["LOCAL_MEDIA_UPLOAD_ENABLED"] = "true"
        with self.assertRaisesRegex(ValueError, "requires LOCAL_MEDIA_SPOOL_ENABLED"):
            validate_worker_environment(env)

        env["LOCAL_MEDIA_SPOOL_ENABLED"] = "true"
        env["TEAM_BOT_QUEUE_ENABLED"] = "false"
        with self.assertRaisesRegex(ValueError, "requires TEAM_BOT_QUEUE_ENABLED"):
            validate_worker_environment(env)

    def test_local_media_spool_directory_must_be_absolute(self):
        env = self.staging_environment()
        env["LOCAL_MEDIA_SPOOL_DIR"] = "relative-spool"
        with self.assertRaisesRegex(ValueError, "absolute path"):
            validate_worker_environment(env)

        env["LOCAL_MEDIA_SPOOL_DIR"] = r"D:\\KiraF-Staging\\MediaSpool"
        self.assertEqual(validate_worker_environment(env), "staging")

    def test_staging_local_worker_requires_matching_frankfurt_webhook_owner(self):
        env = self.staging_environment()
        env["TEAM_BOT_WEBHOOK_OWNER_SERVICE_ID"] = "srv-dcc5cr6q1p3s738efk3g"
        env["RENDER_SERVICE_URL"] = STAGING_ACCEPTANCE_RENDER_URL
        self.assertEqual(validate_worker_environment(env), "staging")

        env = self.staging_environment()
        env["TEAM_BOT_WEBHOOK_OWNER_SERVICE_ID"] = "srv-dcc5cr6q1p3s738efk3g"
        env["RENDER_SERVICE_URL"] = STAGING_RENDER_URL
        with self.assertRaisesRegex(ValueError, "must match the configured Frankfurt Telegram webhook owner"):
            validate_worker_environment(env)

        # test-FRA service ID with wrong URL is rejected at webhook owner matching level
        env = self.staging_environment()
        env["TEAM_BOT_WEBHOOK_OWNER_SERVICE_ID"] = "srv-dc7loojm8hqs738499bg"
        env["RENDER_SERVICE_URL"] = STAGING_RENDER_URL
        with self.assertRaisesRegex(ValueError, "explicit Frankfurt TEAM_BOT_WEBHOOK_OWNER_SERVICE_ID"):
            validate_worker_environment(env)

        # Oregon service ID and URL are rejected at URL allowlist level (not in STAGING_RENDER_URLS)
        env = self.staging_environment()
        env["TEAM_BOT_WEBHOOK_OWNER_SERVICE_ID"] = "srv-dbv15mgm7kps739u5lh0"
        env["RENDER_SERVICE_URL"] = "https://vk-to-telegram-test.onrender.com"
        with self.assertRaisesRegex(ValueError, "approved staging Render service"):
            validate_worker_environment(env)

    def test_local_staging_team_worker_requires_explicit_webhook_owner(self):
        env = self.staging_environment()
        env.pop("TEAM_BOT_WEBHOOK_OWNER_SERVICE_ID")
        with self.assertRaisesRegex(ValueError, "explicit Frankfurt TEAM_BOT_WEBHOOK_OWNER_SERVICE_ID"):
            validate_worker_environment(env)

    def test_staging_rejects_production_render_url(self):
        env = self.staging_environment()
        env["RENDER_SERVICE_URL"] = PRODUCTION_RENDER_URL
        with self.assertRaisesRegex(ValueError, "approved staging Render service"):
            validate_worker_environment(env)

    def test_staging_requires_postgres_team_queue(self):
        env = self.staging_environment()
        env["TEAM_BOT_QUEUE_ENABLED"] = "false"
        with self.assertRaisesRegex(ValueError, "TEAM_BOT_QUEUE_ENABLED"):
            validate_worker_environment(env)

    def test_staging_requires_database_url(self):
        env = self.staging_environment()
        env.pop("DATABASE_URL")
        with self.assertRaisesRegex(ValueError, "DATABASE_URL is not configured"):
            validate_worker_environment(env)

    def test_staging_example_database_url_matches_guard_without_credentials(self):
        template_path = Path(__file__).resolve().parents[1] / ".env.staging.example"
        template = {}
        for line in template_path.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                key, value = stripped.split("=", 1)
                template[key] = value

        database_url = template["DATABASE_URL"]
        validate_staging_database_url(database_url)
        assert "REPLACE_WITH_STAGING_USER" in database_url
        assert "REPLACE_WITH_STAGING_PASSWORD" in database_url

    def test_staging_database_url_requires_exact_target_and_ssl(self):
        invalid_urls = (
            "postgresql://test-user:fake-password@production.example.invalid:27922/"
            "defaultdb?sslmode=require",
            "postgresql://test-user:fake-password@"
            "proba-postgres-test-proba-project.g.aivencloud.com:27922/"
            "production?sslmode=require",
            "postgresql://test-user:fake-password@"
            "proba-postgres-test-proba-project.g.aivencloud.com:5432/"
            "defaultdb?sslmode=require",
            "postgresql://test-user:fake-password@"
            "proba-postgres-test-proba-project.g.aivencloud.com:27922/defaultdb",
        )
        for url in invalid_urls:
            with self.subTest(url=url), self.assertRaises(ValueError):
                validate_staging_database_url(url)

    def test_malformed_staging_database_url_error_does_not_expose_credentials(self):
        secret = "fake-password-not-for-errors"
        malformed_url = (
            f"postgresql://test-user:{secret}@[invalid/defaultdb?sslmode=require"
        )

        with self.assertRaises(ValueError) as error:
            validate_staging_database_url(malformed_url)

        self.assertNotIn(secret, str(error.exception))
        self.assertNotIn(malformed_url, str(error.exception))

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

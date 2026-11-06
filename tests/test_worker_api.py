import unittest

import app as server


class WorkerApiTests(unittest.TestCase):
    def setUp(self):
        self.previous_secret = server.WORKER_SECRET
        server.WORKER_SECRET = "test-local-secret"
        self.client = server.app.test_client()

    def tearDown(self):
        server.WORKER_SECRET = self.previous_secret

    def test_claim_rejects_missing_secret(self):
        response = self.client.post("/worker/claim")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.get_json()["status"], "error")

    def test_claim_accepts_correct_secret(self):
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


if __name__ == "__main__":
    unittest.main()

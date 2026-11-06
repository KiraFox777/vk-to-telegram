import unittest

from avito_queue import claim, complete, enqueue, fail, get_job


class AvitoQueueTests(unittest.TestCase):
    def test_enqueue_claim_complete(self):
        job_id = enqueue("https://www.avito.ru/item/123", 42)
        pending = get_job(job_id)
        self.assertEqual(pending["status"], "pending")
        self.assertEqual(pending["chat_id"], "42")

        claimed = claim()
        self.assertEqual(claimed["id"], job_id)
        self.assertEqual(claimed["status"], "processing")

        complete(job_id, {"sent": True})
        finished = get_job(job_id)
        self.assertEqual(finished["status"], "done")
        self.assertEqual(finished["result"], {"sent": True})

    def test_enqueue_claim_fail(self):
        job_id = enqueue("https://www.cian.ru/rent/flat/123/", 77)
        self.assertEqual(claim()["id"], job_id)
        fail(job_id, "test failure")
        failed = get_job(job_id)
        self.assertEqual(failed["status"], "error")
        self.assertEqual(failed["error"], "test failure")

    def test_empty_queue_returns_none(self):
        # Drain any pending items left by other tests.
        while claim() is not None:
            pass
        self.assertIsNone(claim())


if __name__ == "__main__":
    unittest.main()

import unittest

from avito_queue import claim, complete, enqueue, fail, get_job, begin_send, release_send


class AvitoQueueTests(unittest.TestCase):
    def setUp(self):
        while claim() is not None:
            pass

    def test_enqueue_claim_complete(self):
        job_id = enqueue("https://www.avito.ru/item/123", 42)

        pending = get_job(job_id)
        self.assertEqual(pending["status"], "pending")
        self.assertEqual(pending["chat_id"], "42")

        claimed = claim()
        self.assertEqual(claimed["id"], job_id)
        self.assertEqual(claimed["status"], "processing")

        self.assertTrue(begin_send(job_id))
        self.assertTrue(complete(job_id, {"sent": True}))

        finished = get_job(job_id)
        self.assertEqual(finished["status"], "done")
        self.assertEqual(finished["result"], {"sent": True})

    def test_enqueue_claim_fail(self):
        job_id = enqueue("https://www.cian.ru/rent/flat/123/", 77)

        self.assertEqual(claim()["id"], job_id)
        self.assertTrue(fail(job_id, "test failure"))

        failed = get_job(job_id)
        self.assertEqual(failed["status"], "error")
        self.assertEqual(failed["error"], "test failure")

    def test_error_is_truncated_to_1000_characters(self):
        job_id = enqueue("https://www.avito.ru/item/456", 42)
        claim()

        self.assertTrue(fail(job_id, "x" * 1500))

        failed = get_job(job_id)
        self.assertEqual(len(failed["error"]), 1000)

    def test_claim_does_not_return_same_job_twice(self):
        job_id = enqueue("https://www.cian.ru/rent/flat/789/", 55)

        first_claim = claim()

        self.assertEqual(first_claim["id"], job_id)
        self.assertIsNone(claim())

    def test_empty_queue_returns_none(self):
        self.assertIsNone(claim())

    def test_complete_cannot_overwrite_done_job(self):
        job_id = enqueue("https://www.avito.ru/item/100", 42)
        claim()

        self.assertTrue(begin_send(job_id))
        self.assertTrue(complete(job_id, {"sent": True}))
        self.assertFalse(complete(job_id, {"sent": False}))

        job = get_job(job_id)
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["result"], {"sent": True})

    def test_fail_cannot_overwrite_done_job(self):
        job_id = enqueue("https://www.avito.ru/item/101", 42)
        claim()
        self.assertTrue(begin_send(job_id))
        self.assertTrue(complete(job_id, {"sent": True}))

        self.assertFalse(fail(job_id, "late failure"))

        job = get_job(job_id)
        self.assertEqual(job["status"], "done")
        self.assertIsNone(job["error"])

    def test_complete_cannot_overwrite_failed_job(self):
        job_id = enqueue("https://www.cian.ru/rent/flat/102/", 42)
        claim()
        fail(job_id, "initial failure")

        self.assertFalse(complete(job_id, {"sent": True}))

        job = get_job(job_id)
        self.assertEqual(job["status"], "error")
        self.assertEqual(job["error"], "initial failure")

    def test_unknown_job_transitions_return_false(self):
        self.assertFalse(complete("missing-job", {"sent": True}))
        self.assertFalse(fail("missing-job", "failure"))


    def test_begin_send_only_once(self):
        job_id = enqueue("https://www.avito.ru/item/200", 42)
        claim()

        self.assertTrue(begin_send(job_id))
        self.assertFalse(begin_send(job_id))
        self.assertEqual(get_job(job_id)["status"], "sending")

    def test_complete_requires_sending_status(self):
        job_id = enqueue("https://www.avito.ru/item/201", 42)
        claim()

        self.assertFalse(complete(job_id, {"sent": True}))
        self.assertEqual(get_job(job_id)["status"], "processing")

    def test_fail_cannot_overwrite_sending_job(self):
        job_id = enqueue("https://www.cian.ru/rent/flat/202/", 42)
        claim()
        self.assertTrue(begin_send(job_id))

        self.assertFalse(fail(job_id, "late failure"))
        self.assertEqual(get_job(job_id)["status"], "sending")


    def test_release_send_returns_sending_job_to_processing(self):
        job_id = enqueue("https://www.avito.ru/item/301", 42)
        claim()
        self.assertTrue(begin_send(job_id))

        self.assertTrue(release_send(job_id))
        self.assertEqual(get_job(job_id)["status"], "processing")

    def test_release_send_rejects_other_statuses_and_unknown_jobs(self):
        job_id = enqueue("https://www.avito.ru/item/302", 42)

        self.assertFalse(release_send(job_id))
        self.assertEqual(get_job(job_id)["status"], "pending")
        self.assertFalse(release_send("missing-job"))

        claim()
        self.assertFalse(release_send(job_id))
        self.assertEqual(get_job(job_id)["status"], "processing")

    def test_released_send_can_be_marked_failed(self):
        job_id = enqueue("https://www.cian.ru/rent/flat/303/", 42)
        claim()
        self.assertTrue(begin_send(job_id))

        self.assertTrue(release_send(job_id))
        self.assertTrue(fail(job_id, "Telegram rejected message"))

        job = get_job(job_id)
        self.assertEqual(job["status"], "error")
        self.assertEqual(job["error"], "Telegram rejected message")


if __name__ == "__main__":
    unittest.main()
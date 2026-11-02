import unittest

from delivery_v2.states import (
    DeliveryState, InvalidTransition, JobState,
    transition_delivery, transition_job,
)
from delivery_v2.telegram_result import classify_telegram_response


class StateMachineTests(unittest.TestCase):
    def test_normal_job_flow(self):
        self.assertEqual(transition_job(JobState.RECEIVED, JobState.PENDING), JobState.PENDING)
        self.assertEqual(transition_job(JobState.PENDING, JobState.PROCESSING), JobState.PROCESSING)
        self.assertEqual(transition_job(JobState.PROCESSING, JobState.COMPLETED), JobState.COMPLETED)

    def test_failed_job_retry_requires_operator(self):
        with self.assertRaises(InvalidTransition):
            transition_job(JobState.FAILED, JobState.PENDING)
        self.assertEqual(transition_job(JobState.FAILED, JobState.PENDING, operator_action=True), JobState.PENDING)

    def test_unknown_delivery_cannot_auto_retry(self):
        with self.assertRaises(InvalidTransition):
            transition_delivery(DeliveryState.UNKNOWN, DeliveryState.PENDING)
        self.assertEqual(transition_delivery(DeliveryState.UNKNOWN, DeliveryState.PENDING, operator_action=True), DeliveryState.PENDING)

    def test_sent_is_terminal(self):
        with self.assertRaises(InvalidTransition):
            transition_delivery(DeliveryState.SENT, DeliveryState.PENDING, operator_action=True)


class TelegramResponseTests(unittest.TestCase):
    def test_send_message_requires_ok_and_message_id(self):
        outcome = classify_telegram_response(200, {"ok": True, "result": {"message_id": 123}})
        self.assertEqual(outcome.status, "SENT")
        self.assertEqual(outcome.message_ids, (123,))

    def test_media_group_keeps_every_message_id(self):
        outcome = classify_telegram_response(200, {"ok": True, "result": [{"message_id": 11}, {"message_id": 12}]})
        self.assertEqual(outcome.status, "SENT")
        self.assertEqual(outcome.message_ids, (11, 12))

    def test_http_200_without_valid_telegram_body_is_unknown(self):
        self.assertEqual(classify_telegram_response(200, "not-json").status, "UNKNOWN")
        self.assertEqual(classify_telegram_response(200, {"result": {"message_id": 1}}).status, "UNKNOWN")

    def test_explicit_telegram_rejection_is_failed(self):
        outcome = classify_telegram_response(429, {"ok": False, "error_code": 429, "parameters": {"retry_after": 17}, "description": "Too Many Requests"})
        self.assertEqual(outcome.status, "FAILED")
        self.assertEqual(outcome.retry_after, 17)

    def test_incomplete_media_group_success_is_unknown(self):
        outcome = classify_telegram_response(200, {"ok": True, "result": [{"message_id": 11}, {}]})
        self.assertEqual(outcome.status, "UNKNOWN")


if __name__ == "__main__":
    unittest.main()

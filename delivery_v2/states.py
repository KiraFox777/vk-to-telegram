"""Pure state-machine rules for durable jobs and per-destination deliveries.

This module deliberately performs no I/O and is not wired into app.py.
"""

from enum import Enum


class JobState(str, Enum):
    RECEIVED = "RECEIVED"
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class DeliveryState(str, Enum):
    PENDING = "PENDING"
    SENDING = "SENDING"
    SENT = "SENT"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


class InvalidTransition(ValueError):
    """Raised when a state change is not allowed by the V2 contract."""


_JOB_TRANSITIONS = {
    JobState.RECEIVED: {JobState.PENDING, JobState.FAILED},
    JobState.PENDING: {JobState.PROCESSING, JobState.FAILED},
    JobState.PROCESSING: {JobState.PENDING, JobState.COMPLETED, JobState.FAILED},
    JobState.COMPLETED: set(),
    JobState.FAILED: {JobState.PENDING},  # explicit operator retry only
}

_DELIVERY_TRANSITIONS = {
    DeliveryState.PENDING: {DeliveryState.SENDING, DeliveryState.FAILED},
    DeliveryState.SENDING: {DeliveryState.SENT, DeliveryState.FAILED, DeliveryState.UNKNOWN},
    DeliveryState.SENT: set(),
    DeliveryState.FAILED: {DeliveryState.PENDING},
    DeliveryState.UNKNOWN: {DeliveryState.SENT, DeliveryState.FAILED, DeliveryState.PENDING},
}


def transition_job(current, target, *, operator_action=False):
    current = JobState(current)
    target = JobState(target)
    if target not in _JOB_TRANSITIONS[current]:
        raise InvalidTransition(f"job: {current.value} -> {target.value}")
    if current == JobState.FAILED and target == JobState.PENDING and not operator_action:
        raise InvalidTransition("retrying a failed job requires operator_action=True")
    return target


def transition_delivery(current, target, *, operator_action=False):
    current = DeliveryState(current)
    target = DeliveryState(target)
    if target not in _DELIVERY_TRANSITIONS[current]:
        raise InvalidTransition(f"delivery: {current.value} -> {target.value}")
    if current == DeliveryState.FAILED and target == DeliveryState.PENDING and not operator_action:
        raise InvalidTransition("retrying a failed delivery requires operator_action=True")
    if current == DeliveryState.UNKNOWN and not operator_action:
        raise InvalidTransition("resolving UNKNOWN requires operator_action=True")
    return target

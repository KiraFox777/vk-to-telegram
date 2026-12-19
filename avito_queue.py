from collections import deque
from threading import Lock
from uuid import uuid4
from time import time
from urllib.parse import urlsplit
import re

_jobs = {}
_pending = deque()
_lock = Lock()


CIAN_PROCESSING_RETRY_SECONDS = 15 * 60


def _enqueue_locked(url, chat_id):
    job_id = str(uuid4())
    _jobs[job_id] = {
        "id": job_id,
        "url": url,
        "chat_id": str(chat_id),
        "status": "pending",
        "created_at": time(),
        "result": None,
        "error": None,
    }
    _pending.append(job_id)
    return job_id


def enqueue(url, chat_id):
    with _lock:
        return _enqueue_locked(url, chat_id)


def _cian_listing_key(url):
    """Match the same flat ID across Cian's regional and www hostnames."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        match = re.fullmatch(r"/(rent|sale)/flat/(\d+)/?", parts.path)
        if (host == "cian.ru" or host.endswith(".cian.ru")) and match:
            return ("flat", *match.groups())
    except (ValueError, TypeError):
        pass
    return ("exact", url)


def enqueue_cian_once(url, chat_id):
    """Atomically join an existing active job in this chat, or create one.

    Completed/failed listings can be processed again immediately.
    An old processing job can be retried after a bounded recovery window.
    """
    key = _cian_listing_key(url)
    chat_id = str(chat_id)
    with _lock:
        now = time()
        for job in reversed(_jobs.values()):
            if job["chat_id"] != chat_id or job["status"] not in {
                "pending", "processing", "sending"
            }:
                continue
            if _cian_listing_key(job["url"]) != key:
                continue
            if job["status"] == "processing" and (
                now - job.get("claimed_at", job["created_at"])
                >= CIAN_PROCESSING_RETRY_SECONDS
            ):
                # Expire only processing work; late delivery cannot reserve it.
                job["status"] = "error"
                job["error"] = "Superseded by user retry after processing timeout"
                continue
            return job["id"], False
        return _enqueue_locked(url, chat_id), True

def claim():
    with _lock:
        while _pending:
            job_id = _pending.popleft()
            job = _jobs.get(job_id)
            if job and job["status"] == "pending":
                job["status"] = "processing"
                job["claimed_at"] = time()
                return dict(job)
    return None


def begin_send(job_id):
    """Atomically reserve a processing job for external delivery."""
    with _lock:
        job = _jobs.get(job_id)
        if not job or job["status"] != "processing":
            return False

        job["status"] = "sending"
        return True


def release_send(job_id):
    """Release a send reservation after a confirmed external rejection."""
    with _lock:
        job = _jobs.get(job_id)
        if not job or job["status"] != "sending":
            return False
        job["status"] = "processing"
        return True


def complete(job_id, result):
    """Complete only a job reserved for delivery."""
    with _lock:
        job = _jobs.get(job_id)
        if not job or job["status"] != "sending":
            return False

        job["status"] = "done"
        job["result"] = result
        job["error"] = None
        return True


def fail(job_id, error):
    """Fail a pending or processing job; never overwrite a terminal state."""
    with _lock:
        job = _jobs.get(job_id)
        if not job or job["status"] not in {"pending", "processing"}:
            return False

        job["status"] = "error"
        job["error"] = str(error)[:1000]
        return True


def get_job(job_id):
    with _lock:
        job = _jobs.get(job_id)
        return dict(job) if job else None

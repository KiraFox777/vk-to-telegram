from collections import deque
from threading import Lock
from uuid import uuid4
from time import time

_jobs = {}
_pending = deque()
_lock = Lock()


def enqueue(url, chat_id):
    job_id = str(uuid4())
    with _lock:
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


def claim():
    with _lock:
        while _pending:
            job_id = _pending.popleft()
            job = _jobs.get(job_id)
            if job and job["status"] == "pending":
                job["status"] = "processing"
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

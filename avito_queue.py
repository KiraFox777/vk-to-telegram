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

def complete(job_id, result):
    with _lock:
        if job_id in _jobs:
            _jobs[job_id]["status"] = "done"
            _jobs[job_id]["result"] = result

def fail(job_id, error):
    with _lock:
        if job_id in _jobs:
            _jobs[job_id]["status"] = "error"
            _jobs[job_id]["error"] = str(error)[:1000]

def get_job(job_id):
    with _lock:
        job = _jobs.get(job_id)
        return dict(job) if job else None

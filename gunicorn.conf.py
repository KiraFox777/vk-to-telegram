"""Gunicorn lifecycle hooks for the existing Web Service workers.

Gunicorn discovers this file automatically from its working directory.
Do not install signal handlers here: Gunicorn owns SIGTERM/SIGINT handling.
"""


def worker_exit(server, worker):
    """Stop the app's embedded executor while the worker interpreter is alive."""
    from app import _stop_staging_media_executor

    _stop_staging_media_executor(timeout=10.0)

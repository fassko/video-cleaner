"""Simple in-process background job runner with polling-friendly status.

For a single-user local app, a thread pool is enough — no external queue needed.
"""
from __future__ import annotations

import logging
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Callable

from app.db import database as db

logger = logging.getLogger("video_cleaner.jobs")

_executor = ThreadPoolExecutor(max_workers=2)
_locks: dict[str, threading.Lock] = {}


def _lock_for(project_id: str) -> threading.Lock:
    return _locks.setdefault(project_id, threading.Lock())


def run_job(project_id: str, fn: Callable[[], None], failure_status: str = "failed") -> None:
    """Run `fn` in a background thread, updating project status to `failed` with the
    captured error message if it raises. `fn` is responsible for setting its own
    intermediate/success statuses.
    """

    def _wrapper():
        lock = _lock_for(project_id)
        if not lock.acquire(blocking=False):
            logger.warning("Job already running for project %s, skipping", project_id)
            return
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            logger.error("Job failed for project %s: %s\n%s", project_id, exc, traceback.format_exc())
            db.update_project(project_id, status=failure_status, error=str(exc))
        finally:
            lock.release()

    _executor.submit(_wrapper)

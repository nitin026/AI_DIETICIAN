"""
services/job_service.py
A tiny in-process async job store, so long LLM work stops blocking HTTP.

Why not Celery? Celery buys you durability, retries and multi-worker fan-out at
the cost of Redis/RabbitMQ, a second process to run and deploy, and serialising
every payload. For one FastAPI process generating a meal plan in 30-90s, an
asyncio.Task plus a dict is the right size. The API shape below (submit -> job_id
-> poll) is deliberately the same shape Celery would give you, so swapping the
backing store later touches only this file.

    LIMITATION: state lives in this process's memory. If you run uvicorn with
    --workers > 1, or behind more than one container, a poll can land on a
    worker that never saw the job. Before you scale out, replace `_JOBS` with
    Redis (or use Celery/RQ/arq) — see the notes at the bottom of this file.
"""
from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Literal

from loguru import logger

JobStatus = Literal["queued", "running", "completed", "failed", "cancelled"]

# Finished jobs are kept this long so a slow client can still collect a result.
JOB_TTL_SECONDS = 30 * 60
MAX_JOBS = 500


@dataclass
class Job:
    id: str
    user_id: str
    kind: str
    status: JobStatus = "queued"
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    progress: dict[str, Any] = field(default_factory=dict)
    result: Any = None
    error: str | None = None
    task: asyncio.Task | None = field(default=None, repr=False)

    def touch(self, **changes: Any) -> None:
        for key, value in changes.items():
            setattr(self, key, value)
        self.updated_at = time.time()

    def public(self, include_result: bool = True) -> dict[str, Any]:
        """JSON-safe view for the polling endpoint."""
        payload: dict[str, Any] = {
            "job_id": self.id,
            "kind": self.kind,
            "status": self.status,
            "progress": self.progress,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "elapsed_seconds": round(self.updated_at - self.created_at, 1),
        }
        if self.status in {"failed", "cancelled"}:
            payload["error"] = self.error
        if include_result and self.status == "completed":
            payload["result"] = self.result
        return payload


_JOBS: dict[str, Job] = {}


def _prune() -> None:
    """Drop expired jobs; hard-cap the dict so a busy server can't grow forever."""
    cutoff = time.time() - JOB_TTL_SECONDS
    for job_id, job in list(_JOBS.items()):
        if job.status in {"completed", "failed", "cancelled"} and job.updated_at < cutoff:
            _JOBS.pop(job_id, None)
    if len(_JOBS) > MAX_JOBS:
        finished = sorted(
            (j for j in _JOBS.values() if j.status in {"completed", "failed", "cancelled"}),
            key=lambda j: j.updated_at,
        )
        for job in finished[: len(_JOBS) - MAX_JOBS]:
            _JOBS.pop(job.id, None)


def submit(
    kind: str,
    user_id: str,
    factory: Callable[[Job], Awaitable[Any]],
) -> Job:
    """
    Start `factory(job)` in the background and return the Job immediately.

    `factory` receives the Job so it can report progress:
        async def work(job):
            job.touch(progress={"day": 3, "of": 7})
            return await planner.generate(...)
    """
    _prune()
    job = Job(id=str(uuid.uuid4()), user_id=user_id, kind=kind)
    _JOBS[job.id] = job

    async def runner() -> None:
        job.touch(status="running")
        try:
            result = await factory(job)
            job.touch(status="completed", result=result, progress={**job.progress, "percent": 100})
            logger.info(f"Job {job.id} ({kind}) completed in {job.updated_at - job.created_at:.1f}s")
        except asyncio.CancelledError:
            job.touch(status="cancelled", error="Job was cancelled by the client")
            raise
        except Exception:  # noqa: BLE001 - logged in full, summarised for the client
            # The exception text used to go to the client verbatim. Provider
            # errors carry request URLs and response bodies, which is how an
            # API key reached the browser. The client gets a reference it can
            # quote; the detail stays in the server log.
            logger.exception(f"Job {job.id} ({kind}) failed")
            job.touch(
                status="failed",
                error=f"The server could not finish this request (reference {job.id[:8]}).",
            )

    job.task = asyncio.create_task(runner(), name=f"job:{kind}:{job.id}")
    return job


def get(job_id: str, user_id: str | None = None) -> Job | None:
    """Fetch a job. When `user_id` is given, refuse to leak another user's job."""
    job = _JOBS.get(job_id)
    if job is None:
        return None
    if user_id is not None and job.user_id != user_id:
        return None
    return job


def cancel(job_id: str, user_id: str | None = None) -> bool:
    job = get(job_id, user_id)
    if job is None or job.task is None or job.task.done():
        return False
    job.task.cancel()
    return True


def list_for_user(user_id: str) -> list[dict[str, Any]]:
    return [j.public(include_result=False) for j in _JOBS.values() if j.user_id == user_id]


# ── Scaling out ───────────────────────────────────────────────────────────────
# When one process is no longer enough, keep `submit`/`get` as the public API and
# change what's behind them:
#
#   Option A — Redis-backed store (smallest change): store Job dicts in Redis
#   with the same TTL, keep asyncio.create_task for execution, and run a single
#   worker process dedicated to generation. Polls from any web worker then work.
#
#   Option B — Celery / RQ / arq (durable): `submit` enqueues a task, `get` reads
#   the task's state from the result backend. Survives restarts, gives you retries
#   and scheduled work. Costs you a broker and a worker deployment.
#
# FastAPI's own BackgroundTasks is NOT an option here: it runs after the response
# is sent but gives you no handle, so there is nothing to poll.

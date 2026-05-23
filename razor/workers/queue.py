"""Async task queue for background execution.

Supports:
- In-memory queue (default, no external deps)
- Redis-backed queue (optional, via redis package)
- Task status tracking, retries, failure handling
"""

from __future__ import annotations

import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor, Future
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable


class TaskStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    RETRYING = "retrying"
    CANCELLED = "cancelled"


@dataclass
class TaskResult:
    """Result of an async task execution."""

    task_id: str
    status: TaskStatus
    result: Any = None
    error: str | None = None
    attempts: int = 0
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    completed_at: float | None = None
    metadata: dict = field(default_factory=dict)

    @property
    def latency_ms(self) -> float | None:
        if self.started_at and self.completed_at:
            return (self.completed_at - self.started_at) * 1000
        return None


class AsyncTaskQueue:
    """In-memory async task queue with ThreadPoolExecutor.

    Thread-safe. Tasks are submitted as callables and executed in background.
    """

    def __init__(self, max_workers: int = 4, max_retries: int = 3):
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="razor-task")
        self._tasks: dict[str, TaskResult] = {}
        self._futures: dict[str, Future] = {}
        self._lock = threading.Lock()
        self._max_retries = max_retries

    def submit(
        self,
        fn: Callable,
        *args: Any,
        task_id: str | None = None,
        retries: int | None = None,
        metadata: dict | None = None,
        **kwargs: Any,
    ) -> str:
        """Submit a callable for background execution. Returns task_id."""
        task_id = task_id or str(uuid.uuid4())
        max_retries = retries if retries is not None else self._max_retries

        with self._lock:
            self._tasks[task_id] = TaskResult(
                task_id=task_id,
                status=TaskStatus.PENDING,
                metadata=metadata or {},
            )

        def _run() -> Any:
            result = self._tasks[task_id]
            result.status = TaskStatus.RUNNING
            result.started_at = time.time()
            result.attempts += 1
            try:
                output = fn(*args, **kwargs)
                result.result = output
                result.status = TaskStatus.COMPLETED
                result.completed_at = time.time()
                return output
            except Exception as e:
                if result.attempts < max_retries:
                    result.status = TaskStatus.RETRYING
                    # Exponential backoff
                    time.sleep(min(2 ** result.attempts, 30))
                    return _run()
                else:
                    result.status = TaskStatus.FAILED
                    result.error = f"{type(e).__name__}: {e}\n{traceback.format_exc()}"
                    result.completed_at = time.time()
                    return None

        future = self._executor.submit(_run)
        with self._lock:
            self._futures[task_id] = future

        return task_id

    def get(self, task_id: str) -> TaskResult | None:
        """Get task status and result."""
        with self._lock:
            return self._tasks.get(task_id)

    def cancel(self, task_id: str) -> bool:
        """Cancel a pending task. Returns True if cancelled."""
        with self._lock:
            task = self._tasks.get(task_id)
            if task and task.status == TaskStatus.PENDING:
                future = self._futures.get(task_id)
                if future:
                    future.cancel()
                task.status = TaskStatus.CANCELLED
                return True
            return False

    def list_tasks(self, status: TaskStatus | None = None, limit: int = 50) -> list[TaskResult]:
        """List tasks, optionally filtered by status."""
        with self._lock:
            tasks = list(self._tasks.values())
        if status:
            tasks = [t for t in tasks if t.status == status]
        tasks.sort(key=lambda t: t.created_at, reverse=True)
        return tasks[:limit]

    def stats(self) -> dict[str, int]:
        """Return task counts by status."""
        with self._lock:
            counts: dict[str, int] = {}
            for task in self._tasks.values():
                counts[task.status.value] = counts.get(task.status.value, 0) + 1
            return counts

    def shutdown(self, wait: bool = True) -> None:
        """Shutdown the executor."""
        self._executor.shutdown(wait=wait)


class RedisTaskQueue:
    """Redis-backed task queue (optional, requires redis package).

    Drop-in replacement for AsyncTaskQueue with persistence.
    """

    def __init__(self, redis_url: str = "redis://localhost:6379/0", queue_name: str = "razor:tasks"):
        try:
            import redis
        except ImportError:
            raise RuntimeError("redis package required: pip install redis")
        self._redis = redis.from_url(redis_url, decode_responses=True)
        self._queue_name = queue_name
        self._results_prefix = f"{queue_name}:results"

    def submit(self, fn: Callable, *args: Any, task_id: str | None = None, **kwargs: Any) -> str:
        """Enqueue task. fn must be picklable."""
        import pickle
        import json

        task_id = task_id or str(uuid.uuid4())
        payload = pickle.dumps((fn, args, kwargs))
        self._redis.hset(f"{self._results_prefix}:{task_id}", mapping={
            "status": TaskStatus.PENDING.value,
            "created_at": str(time.time()),
            "attempts": "0",
        })
        self._redis.rpush(self._queue_name, json.dumps({"task_id": task_id, "payload": payload.hex()}))
        return task_id

    def get(self, task_id: str) -> TaskResult | None:
        """Get task result from Redis."""
        data = self._redis.hgetall(f"{self._results_prefix}:{task_id}")
        if not data:
            return None
        return TaskResult(
            task_id=task_id,
            status=TaskStatus(data.get("status", "pending")),
            result=data.get("result"),
            error=data.get("error"),
            attempts=int(data.get("attempts", 0)),
            created_at=float(data.get("created_at", 0)),
            started_at=float(data["started_at"]) if "started_at" in data else None,
            completed_at=float(data["completed_at"]) if "completed_at" in data else None,
        )

    def stats(self) -> dict[str, int]:
        """Return queue stats."""
        pending = self._redis.llen(self._queue_name)
        return {"pending": pending}

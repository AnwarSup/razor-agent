"""Streaming API — SSE (Server-Sent Events) endpoints for real-time execution.

Provides:
- POST /stream/run → SSE stream of execution events
- Progress updates, cost tracking, and result streaming
- Compatible with EventSource API in browsers

Zero external deps — uses FastAPI StreamingResponse.
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from razor.api.auth import require_token
from razor.api.deps import engine
from razor.runtime.planner import TaskEnvelope

router = APIRouter(tags=["streaming"])


def _sse_event(event: str, data: dict[str, Any], event_id: str | None = None) -> str:
    """Format a Server-Sent Event."""
    lines = []
    if event_id:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event}")
    lines.append(f"data: {json.dumps(data, default=str)}")
    lines.append("")
    lines.append("")
    return "\n".join(lines)


@router.post("/stream/run")
async def stream_run(request: Request, _: None = Depends(require_token)):
    """Stream execution progress via SSE.

    Sends events:
    - start: task started
    - planning: execution plan created
    - progress: step progress updates
    - cost: running cost update
    - complete: final result
    - error: if execution fails
    """
    body = await request.json()
    task_text = body.get("task", "")
    mode = body.get("mode")
    budget = body.get("budget")
    metadata = body.get("metadata", {})

    if not task_text:
        async def error_stream():
            yield _sse_event("error", {"message": "No task provided"})
        return StreamingResponse(error_stream(), media_type="text/event-stream")

    async def event_generator():
        stream_id = str(uuid.uuid4())[:8]
        start_time = time.perf_counter()

        # Event: start
        yield _sse_event("start", {
            "stream_id": stream_id,
            "task": task_text[:200],
            "mode": mode or "auto",
        }, event_id=f"{stream_id}-0")

        # Build envelope
        envelope = TaskEnvelope(
            user_input=task_text,
            source="stream",
            budget={"cost_ceiling_usd": budget} if budget else {},
            metadata=metadata,
        )
        if mode:
            envelope.constraints["forced_mode"] = mode

        # Event: planning
        yield _sse_event("planning", {
            "stage": "retrieval",
            "message": "Retrieving context and planning execution...",
        }, event_id=f"{stream_id}-1")

        # Execute with progress tracking
        yield _sse_event("planning", {
            "stage": "executing",
            "message": "Running task through Razor pipeline...",
        }, event_id=f"{stream_id}-2")

        try:
            result = engine.run(envelope)

            # Event: progress (post-execution details)
            razorcut = result.razorcut_report or {}
            delta = result.delta_report or {}
            yield _sse_event("progress", {
                "stage": "completed",
                "mode_used": result.mode_used,
                "provider": result.provider_used,
                "model": result.model_used,
                "token_usage": result.token_usage,
                "cost_usd": result.cost_estimate_usd,
                "latency_ms": result.latency_ms,
                "savings": {
                    "razorcut_tokens": razorcut.get("saved_tokens", 0),
                    "delta_reused": len(delta.get("reused_trace_ids", [])),
                },
            }, event_id=f"{stream_id}-3")

            # Event: cost update
            elapsed = time.perf_counter() - start_time
            yield _sse_event("cost", {
                "total_cost_usd": result.cost_estimate_usd,
                "saved_usd": (razorcut.get("saved_tokens", 0) + delta.get("reusable_tokens_estimate", 0)) / 1000 * 0.01,
                "elapsed_ms": round(elapsed * 1000),
            }, event_id=f"{stream_id}-4")

            # Event: complete
            yield _sse_event("complete", {
                "status": result.status,
                "summary": result.summary,
                "trace_id": result.trace_id,
                "task_id": result.task_id,
                "mode_used": result.mode_used,
                "cost_usd": result.cost_estimate_usd,
                "latency_ms": result.latency_ms,
                "token_usage": result.token_usage,
                "verification": result.verification,
                "failure": result.failure,
            }, event_id=f"{stream_id}-5")

        except Exception as e:
            elapsed = time.perf_counter() - start_time
            yield _sse_event("error", {
                "message": str(e),
                "elapsed_ms": round(elapsed * 1000),
            }, event_id=f"{stream_id}-err")

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/stream/health")
async def stream_health():
    """Health check for streaming endpoint."""
    return {"status": "ok", "streaming": True}

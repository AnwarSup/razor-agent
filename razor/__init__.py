"""Razor Agent — Provider-agnostic autonomous execution runtime.

Razor Agent routes each task through the cheapest reliable execution path,
then crystallizes repeated successful workflows into reusable procedural assets.

Key differentiators vs Hermes / OpenClaw:
- Procedural-first: deterministic skills before expensive LLM reasoning
- Provider-agnostic: pluggable LLM, TTS, image, embedding providers
- Budget-aware: token/cost routing with enforcement
- Skill crystallization: auto-promote repeated workflows into runtime assets
- Policy-bounded: governance guardrails on all execution

Usage:
    razor run "deploy my app to staging"
    razor plan "analyze this log file"
    razor status
"""

__version__ = "0.1.0"
__all__ = ["ExecutionEngine", "TaskEnvelope", "ExecutionPlan", "ExecutionResult"]

from razor.runtime.engine import ExecutionEngine
from razor.runtime.planner import TaskEnvelope, ExecutionPlan
from razor.runtime.executor import ExecutionResult

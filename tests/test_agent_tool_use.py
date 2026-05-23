"""Tests for agentic tool-use loop."""

from __future__ import annotations

from razor.runtime.executor import AgentRunner
from razor.runtime.planner import ExecutionPlan, TaskEnvelope
from razor.tools.registry import ToolRegistry


class _ToolProvider:
    name = "tool_provider"
    model = "tool_model"
    cost_per_1k_tokens_usd = 0.0
    avg_latency_ms = 10

    def __init__(self):
        self.calls = 0
        self.prompts: list[str] = []

    def call(self, prompt, input_tokens, output_tokens):
        self.calls += 1
        self.prompts.append(prompt)
        if self.calls == 1:
            return {"choices": [{"message": {"content": 'Need data\nTOOL_CALL: add {"a": 2, "b": 3}'}}]}
        return {"choices": [{"message": {"content": "Tool result received. DONE"}}]}


def _plan():
    return ExecutionPlan(mode="agentic", selected_model="premium")


def _env(text="use a tool"):
    return TaskEnvelope(user_input=text)


def test_agent_runner_injects_available_tools_into_prompt():
    tools = ToolRegistry()
    tools.register("add", lambda a, b: a + b, schema={"type": "object"}, description="Add numbers")
    provider = _ToolProvider()
    runner = AgentRunner(provider=provider, tool_registry=tools)

    runner.run(_env(), _plan())

    assert "available_tools" in provider.prompts[0]
    assert "TOOL_CALL" in provider.prompts[0]
    assert "Add numbers" in provider.prompts[0]


def test_agentic_loop_executes_tool_call_and_records_it():
    tools = ToolRegistry()
    tools.register("add", lambda a, b: a + b)
    provider = _ToolProvider()
    runner = AgentRunner(provider=provider, tool_registry=tools)

    result = runner.run(_env(), _plan())

    assert result.status == "completed"
    assert result.tool_calls == [{"tool": "add", "args": {"a": 2, "b": 3}, "status": "ok", "output": 5, "error": None}]
    assert "Tool Results" in provider.prompts[1]
    assert "5" in provider.prompts[1]


def test_extract_tool_call_invalid_json_is_failed():
    runner = AgentRunner(tool_registry=ToolRegistry())
    calls = runner._execute_tool_calls_from_text('TOOL_CALL: add {"a": 2')
    assert calls[0]["tool"] == "add"
    assert calls[0]["status"] == "failed"
    assert "invalid_tool_json" in calls[0]["error"]


def test_agentic_tool_call_missing_tool_is_recorded_failed():
    runner = AgentRunner(tool_registry=ToolRegistry())
    calls = runner._execute_tool_calls_from_text('TOOL_CALL: missing {"x": 1}')
    assert calls[0]["tool"] == "missing"
    assert calls[0]["status"] == "failed"
    assert "tool_not_found" in calls[0]["error"]

"""Tests for RazorPlugin, RazorEval, and RazorMemoryIndex."""

import json
from pathlib import Path

from razor.eval import EvalCase, RazorEval
from razor.memory.index import RazorMemoryIndex
from razor.memory.semantic import SemanticStore
from razor.plugins import PluginSpec, RazorPluginManager
from razor.runtime.engine import ExecutionEngine
from razor.providers.base import BaseProvider


class DummyProvider(BaseProvider):
    @property
    def name(self):
        return "dummy"

    @property
    def model(self):
        return "dummy-1"

    @property
    def kind(self):
        return "llm"

    @property
    def is_free(self):
        return True

    @property
    def cost_per_1k_tokens_usd(self):
        return 0.0

    @property
    def intelligence_score(self):
        return 0.6

    @property
    def avg_latency_ms(self):
        return 50

    def is_available(self):
        return True

    def complete(self, prompt: str, **kwargs):
        return {"text": "ok"}

    def call(self, **kwargs):
        return self.complete(kwargs.get("prompt", ""), **kwargs)


def test_plugin_manager_registers_provider():
    engine = ExecutionEngine()
    mgr = RazorPluginManager(engine.provider_registry, engine.tool_registry)
    loaded = mgr.load_specs([PluginSpec(name="dummy", kind="provider", import_path="tests.test_plugins_eval_memory:DummyProvider")])
    assert loaded == ["dummy"]
    assert engine.provider_registry.get("dummy") is not None


def test_razoreval_runs_cases():
    engine = ExecutionEngine()
    engine.register_provider(DummyProvider())
    ev = RazorEval(engine)
    results = ev.run_cases([EvalCase(task="summarize this", expected_status="completed")])
    assert len(results) == 1
    assert results[0].task == "summarize this"


def test_memory_index_search_semantic():
    sem = SemanticStore()
    sem.set("payment-failure", "retry backoff and check gateway")
    idx = RazorMemoryIndex(sem, None)
    hits = idx.search("gateway payment", limit=5)
    assert hits
    assert hits[0].source == "semantic"

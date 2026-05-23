"""Tests for provider and tool registries."""

from razor.providers.registry import ProviderRegistry
from razor.providers.llm.openai_compat import OpenAICompatibleProvider
from razor.providers.llm.mimo import MiMoProvider
from razor.tools.registry import ToolRegistry


class TestProviderRegistry:
    def test_register_and_select(self):
        reg = ProviderRegistry()
        reg.register(OpenAICompatibleProvider(api_key="test", provider_name="test-free", is_free=True))
        selected = reg.select(kind="llm", budget={"prefer_free": True})
        assert selected is not None
        assert selected.name == "test-free"

    def test_get_by_name(self):
        reg = ProviderRegistry()
        reg.register(MiMoProvider())
        p = reg.get("mimo-pro")
        assert p is not None


class TestToolRegistry:
    def test_register_tool(self):
        reg = ToolRegistry()
        reg.register("echo", lambda x: x)
        assert "echo" in reg.list()
        assert reg.get("echo")("hello") == "hello"

    def test_describe_tool(self):
        reg = ToolRegistry()
        reg.register(
            "add",
            lambda a, b: a + b,
            schema={"type": "object", "properties": {"a": {"type": "number"}, "b": {"type": "number"}}},
            description="Add two numbers",
        )
        desc = reg.describe()
        assert desc[0]["name"] == "add"
        assert desc[0]["description"] == "Add two numbers"
        assert "schema" in desc[0]

    def test_call_tool_success_and_failure(self):
        reg = ToolRegistry()
        reg.register("add", lambda a, b: a + b)
        assert reg.call("add", {"a": 2, "b": 3})["output"] == 5
        assert reg.call("missing", {})["ok"] is False
        assert reg.call("add", {"a": 2})["ok"] is False

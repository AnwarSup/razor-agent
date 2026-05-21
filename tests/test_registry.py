"""Tests for provider and tool registries."""

from razor.providers.registry import ProviderRegistry
from razor.providers.llm.mimo import MiMoProvider
from razor.tools.registry import ToolRegistry


class TestProviderRegistry:
    def test_register_and_select(self):
        reg = ProviderRegistry()
        reg.register(MiMoProvider(is_free=True))
        selected = reg.select(kind="llm", budget={"prefer_free": True})
        assert selected is not None
        assert selected.name == "mimo-free"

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

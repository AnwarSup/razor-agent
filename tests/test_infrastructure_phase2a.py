"""Tests for infrastructure modules: config, db, providers, state, storage, dispatch, webhooks."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import yaml

from razor.config import (
    BudgetConfig,
    MemoryConfig,
    PolicyConfig,
    ProviderConfig,
    RazorConfig,
)
from razor.db import SafeDB
from razor.providers.factory import ProviderFactory
from razor.providers.llm.anthropic import AnthropicProvider
from razor.providers.llm.openai import OpenAIProvider
from razor.providers.llm.openai_compat import OpenAICompatibleProvider
from razor.providers.llm.mimo import MiMoProvider
from razor.runtime.state import ExecutionState
from razor.storage.backend import Backend
from razor.tools.dispatch import ToolDispatcher
from razor.tools.registry import ToolRegistry
from razor.webhooks.dispatcher import WebhookDispatcher, sign_payload


# ---------------------------------------------------------------------------
# 1. Config — RazorConfig
# ---------------------------------------------------------------------------
class TestRazorConfig:
    def test_default_config_has_reference_grade_provider_stack(self):
        cfg = RazorConfig.default()
        assert len(cfg.providers) == 5
        names = [p.name for p in cfg.providers]
        assert "freemodel" in names
        assert "freemodel-claude" in names
        assert "mimo-free" in names
        assert "openai" in names
        assert "anthropic" in names
        assert cfg.fallback_providers[:2] == ["freemodel", "freemodel-claude"]

    def test_default_config_values(self):
        cfg = RazorConfig.default()
        assert cfg.app_name == "Razor Agent"
        assert cfg.debug is False
        assert cfg.default_mode == "hybrid"
        assert cfg.telemetry is True
        assert cfg.log_level == "INFO"

    def test_default_budget_config(self):
        cfg = RazorConfig.default()
        assert cfg.budget.token_ceiling == 120000
        assert cfg.budget.cost_ceiling_usd == 1.0
        assert cfg.budget.max_retries == 3
        assert cfg.budget.prefer_procedural is True

    def test_default_policy_config(self):
        cfg = RazorConfig.default()
        assert cfg.policy.allow_network is True
        assert cfg.policy.max_spend_per_task_usd == 1.0
        assert cfg.policy.blocked_domains == []

    def test_from_file_missing_returns_default(self, tmp_path: Path):
        cfg = RazorConfig.from_file(tmp_path / "nonexistent.yaml")
        assert cfg.default_mode == "hybrid"
        assert len(cfg.providers) == 5

    def test_from_file_loads_yaml(self, tmp_path: Path):
        data = {
            "debug": True,
            "default_mode": "procedural",
            "budget": {"token_ceiling": 10000, "max_retries": 5},
            "providers": [
                {"name": "custom-llm", "kind": "llm", "priority": 1}
            ],
        }
        cfg_path = tmp_path / "config.yaml"
        cfg_path.write_text(yaml.dump(data))
        cfg = RazorConfig.from_file(cfg_path)
        assert cfg.debug is True
        assert cfg.default_mode == "procedural"
        assert cfg.budget.token_ceiling == 10000
        assert cfg.budget.max_retries == 5
        assert len(cfg.providers) == 1
        assert cfg.providers[0].name == "custom-llm"
        assert cfg.providers[0].priority == 1

    def test_from_file_empty_yaml(self, tmp_path: Path):
        cfg_path = tmp_path / "empty.yaml"
        cfg_path.write_text("")
        cfg = RazorConfig.from_file(cfg_path)
        assert len(cfg.providers) == 5  # falls back to default

    def test_to_file_roundtrip(self, tmp_path: Path):
        cfg = RazorConfig(
            debug=True,
            default_mode="agentic",
            providers=[
                ProviderConfig(name="test-provider", kind="llm", api_key="sk-test", priority=5)
            ],
        )
        out_path = tmp_path / "out.yaml"
        cfg.to_file(out_path)
        assert out_path.exists()
        # Check file permissions (0o600)
        mode = out_path.stat().st_mode & 0o777
        assert mode == 0o600

        loaded = RazorConfig.from_file(out_path)
        assert loaded.debug is True
        assert loaded.default_mode == "agentic"
        assert len(loaded.providers) == 1
        assert loaded.providers[0].name == "test-provider"
        assert loaded.providers[0].api_key == "sk-test"

    def test_nested_config_access(self):
        cfg = RazorConfig(
            budget=BudgetConfig(token_ceiling=5000, cost_ceiling_usd=2.5),
            policy=PolicyConfig(max_spend_per_task_usd=10.0),
            memory=MemoryConfig(max_episodes=5000),
        )
        assert cfg.budget.token_ceiling == 5000
        assert cfg.budget.cost_ceiling_usd == 2.5
        assert cfg.policy.max_spend_per_task_usd == 10.0
        assert cfg.memory.max_episodes == 5000

    def test_provider_config_extra_fields(self):
        pc = ProviderConfig(name="test", kind="llm", extra={"cost_per_1k_tokens": 0.5})
        assert pc.extra["cost_per_1k_tokens"] == 0.5
        assert pc.enabled is True
        assert pc.is_free is False


# ---------------------------------------------------------------------------
# 2. Database — SafeDB
# ---------------------------------------------------------------------------
class TestSafeDB:
    def test_connection_creates_file(self, tmp_path: Path):
        db_path = tmp_path / "test.db"
        SafeDB(db_path)
        assert db_path.exists()

    def test_wal_mode(self, tmp_path: Path):
        db_path = tmp_path / "test.db"
        db = SafeDB(db_path)
        with db.read() as conn:
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            assert mode == "wal"

    def test_database_file_permissions(self, tmp_path: Path):
        db_path = tmp_path / "test.db"
        SafeDB(db_path)
        mode = db_path.stat().st_mode & 0o777
        assert mode == 0o600

    def test_execute_creates_table_and_inserts(self, tmp_path: Path):
        db = SafeDB(tmp_path / "test.db")
        db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)")
        db.execute("INSERT INTO users (name) VALUES (?)", ("Alice",))
        rows = db.fetchall("SELECT * FROM users")
        assert len(rows) == 1
        assert rows[0]["name"] == "Alice"

    def test_write_context_manager_commits(self, tmp_path: Path):
        db = SafeDB(tmp_path / "test.db")
        db.execute("CREATE TABLE log (msg TEXT)")
        with db.write() as conn:
            conn.execute("INSERT INTO log (msg) VALUES (?)", ("hello",))
        rows = db.fetchall("SELECT msg FROM log")
        assert rows[0]["msg"] == "hello"

    def test_write_context_manager_rollback_on_error(self, tmp_path: Path):
        db = SafeDB(tmp_path / "test.db")
        db.execute("CREATE TABLE log (msg TEXT)")
        try:
            with db.write() as conn:
                conn.execute("INSERT INTO log (msg) VALUES (?)", ("will_rollback",))
                raise ValueError("boom")
        except ValueError:
            pass
        rows = db.fetchall("SELECT msg FROM log")
        assert len(rows) == 0

    def test_row_factory_is_dict_like(self, tmp_path: Path):
        db = SafeDB(tmp_path / "test.db")
        db.execute("CREATE TABLE t (id INTEGER, val TEXT)")
        db.execute("INSERT INTO t VALUES (1, 'x')")
        with db.read() as conn:
            row = conn.execute("SELECT * FROM t").fetchone()
            assert row["id"] == 1
            assert row["val"] == "x"


# ---------------------------------------------------------------------------
# 3. Provider Factory
# ---------------------------------------------------------------------------
class TestProviderFactory:
    def test_from_env_no_keys_returns_mimo_fallback(self):
        env = {
            k: "" for k in [
                "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "FREEMODEL_API_KEY",
                "GEMINI_API_KEY", "COHERE_API_KEY", "MIMO_API_KEY", "MIMO_FREE",
            ]
        }
        with patch.dict(os.environ, env, clear=True):
            providers = ProviderFactory.from_env()
            assert len(providers) == 1
            assert isinstance(providers[0], MiMoProvider)
            assert providers[0].is_free is True

    def test_from_env_openai_only(self):
        env = {
            "OPENAI_API_KEY": "sk-test",
            "ANTHROPIC_API_KEY": "",
            "FREEMODEL_API_KEY": "",
            "GEMINI_API_KEY": "",
            "COHERE_API_KEY": "",
            "MIMO_API_KEY": "",
            "MIMO_FREE": "",
        }
        with patch.dict(os.environ, env, clear=True):
            providers = ProviderFactory.from_env()
            assert len(providers) == 1
            names = [p.name for p in providers]
            assert "openai" in names

    def test_from_env_anthropic_only(self):
        env = {
            "OPENAI_API_KEY": "",
            "ANTHROPIC_API_KEY": "sk-ant-test",
            "FREEMODEL_API_KEY": "",
            "GEMINI_API_KEY": "",
            "COHERE_API_KEY": "",
            "MIMO_API_KEY": "",
            "MIMO_FREE": "",
        }
        with patch.dict(os.environ, env, clear=True):
            providers = ProviderFactory.from_env()
            assert len(providers) == 1
            names = [p.name for p in providers]
            assert "anthropic" in names

    def test_from_env_all_providers(self):
        env = {
            "OPENAI_API_KEY": "sk-openai",
            "ANTHROPIC_API_KEY": "sk-ant",
            "FREEMODEL_API_KEY": "sk-fm",
            "GEMINI_API_KEY": "sk-gem",
            "COHERE_API_KEY": "sk-coh",
            "MIMO_API_KEY": "sk-mimo",
            "MIMO_FREE": "",
        }
        with patch.dict(os.environ, env, clear=True):
            providers = ProviderFactory.from_env()
            # openai, anthropic, freemodel (openai-compat), freemodel-claude (anthropic), gemini, cohere, mimo
            assert len(providers) == 7

    def test_from_env_mimo_free_key(self):
        env = {
            "OPENAI_API_KEY": "",
            "ANTHROPIC_API_KEY": "",
            "FREEMODEL_API_KEY": "",
            "GEMINI_API_KEY": "",
            "COHERE_API_KEY": "",
            "MIMO_API_KEY": "",
            "MIMO_FREE": "1",
        }
        with patch.dict(os.environ, env, clear=True):
            providers = ProviderFactory.from_env()
            assert len(providers) == 1
            assert isinstance(providers[0], MiMoProvider)
            assert providers[0].is_free is True

    def test_from_config_openai_provider(self):
        cfg = MagicMock()
        pc = MagicMock()
        pc.enabled = True
        pc.kind = "llm"
        pc.name = "openai"
        pc.api_key = "sk-test"
        pc.base_url = None
        pc.model = "gpt-4o"
        pc.priority = 2
        pc.extra = {}
        cfg.providers = [pc]
        providers = ProviderFactory.from_config(cfg)
        assert len(providers) == 1
        assert isinstance(providers[0], OpenAICompatibleProvider)

    def test_from_config_anthropic_provider(self):
        cfg = MagicMock()
        pc = MagicMock()
        pc.enabled = True
        pc.kind = "llm"
        pc.name = "anthropic"
        pc.api_key = "sk-ant"
        pc.base_url = None
        pc.model = "claude-3-5-sonnet"
        pc.priority = 3
        pc.extra = {}
        cfg.providers = [pc]
        providers = ProviderFactory.from_config(cfg)
        assert len(providers) == 1
        assert isinstance(providers[0], AnthropicProvider)

    def test_from_config_disabled_provider_skipped(self):
        cfg = MagicMock()
        pc = MagicMock()
        pc.enabled = False
        pc.kind = "llm"
        pc.name = "openai"
        cfg.providers = [pc]
        providers = ProviderFactory.from_config(cfg)
        assert len(providers) == 0

    def test_from_config_non_llm_kind_skipped(self):
        cfg = MagicMock()
        pc = MagicMock()
        pc.enabled = True
        pc.kind = "tts"
        pc.name = "openai"
        cfg.providers = [pc]
        providers = ProviderFactory.from_config(cfg)
        assert len(providers) == 0

    def test_from_config_mimo_provider(self):
        cfg = MagicMock()
        pc = MagicMock()
        pc.enabled = True
        pc.kind = "llm"
        pc.name = "mimo"
        pc.api_key = "sk-mimo"
        pc.base_url = None
        pc.model = "mi-mo-v2.5"
        pc.is_free = False
        cfg.providers = [pc]
        providers = ProviderFactory.from_config(cfg)
        assert len(providers) == 1
        assert isinstance(providers[0], MiMoProvider)

    def test_from_config_claude_in_name(self):
        """'claude' in name should map to AnthropicProvider."""
        cfg = MagicMock()
        pc = MagicMock()
        pc.enabled = True
        pc.kind = "llm"
        pc.name = "my-claude-endpoint"
        pc.api_key = "sk-ant"
        pc.model = "claude-3-5-sonnet"
        pc.priority = 3
        pc.extra = {}
        cfg.providers = [pc]
        providers = ProviderFactory.from_config(cfg)
        assert len(providers) == 1
        assert isinstance(providers[0], AnthropicProvider)


# ---------------------------------------------------------------------------
# 4. OpenAI Provider Adapter
# ---------------------------------------------------------------------------
class TestOpenAIProvider:
    def test_properties(self):
        p = OpenAIProvider(api_key="sk-test", model="gpt-4o")
        assert p.name == "openai"
        assert p.kind == "llm"
        assert p.model == "gpt-4o"
        assert p.priority == 2
        assert p.cost_per_1k_tokens_usd == 1.2
        assert p.intelligence_score == 0.95
        assert p.supports_tools is True

    def test_is_available_with_key(self):
        p = OpenAIProvider(api_key="sk-test")
        assert p.is_available() is True

    def test_is_available_without_key(self):
        p = OpenAIProvider(api_key="")
        # depends on SDK presence, but without key should be False
        assert p.is_available() is False

    def test_call_raises_without_sdk_or_httpx(self):
        p = OpenAIProvider(api_key="")
        with patch("razor.providers.llm.openai._OPENAI_SDK", False), \
             patch("razor.providers.llm.openai._HTTPX_OK", False):
            with pytest.raises(RuntimeError, match="no SDK or httpx"):
                p.call(prompt="hello")

    def test_call_via_httpx(self):
        p = OpenAIProvider(api_key="sk-test", model="gpt-4o")
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "choices": [{"message": {"content": "Hi there!"}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            "model": "gpt-4o",
        }
        mock_resp.raise_for_status = MagicMock()
        with patch("razor.providers.llm.openai._OPENAI_SDK", False), \
             patch("razor.providers.llm.openai._HTTPX_OK", True), \
             patch("razor.providers.llm.openai.httpx.post", return_value=mock_resp) as mock_post:
            p._client = None
            result = p.call(prompt="hello")
            mock_post.assert_called_once()
            assert result["choices"][0]["message"]["content"] == "Hi there!"
            assert result["usage"]["input_tokens"] == 10
            assert result["usage"]["output_tokens"] == 5
            assert result["model"] == "gpt-4o"
            assert "latency_ms" in result

    def test_call_builds_messages_from_prompt(self):
        p = OpenAIProvider(api_key="sk-test", model="gpt-4o")
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "choices": [{"message": {"content": "ok"}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            "model": "gpt-4o",
        }
        mock_resp.raise_for_status = MagicMock()
        with patch("razor.providers.llm.openai._OPENAI_SDK", False), \
             patch("razor.providers.llm.openai._HTTPX_OK", True), \
             patch("razor.providers.llm.openai.httpx.post", return_value=mock_resp) as mock_post:
            p._client = None
            p.call(prompt="test", system="Be helpful")
            call_args = mock_post.call_args
            json_body = call_args[1]["json"]
            messages = json_body["messages"]
            assert messages[0]["role"] == "system"
            assert messages[0]["content"] == "Be helpful"
            assert messages[1]["role"] == "user"
            assert messages[1]["content"] == "test"

    def test_call_httpx_error_raises(self):
        p = OpenAIProvider(api_key="sk-test")
        mock_resp = MagicMock()
        mock_resp.raise_for_status.side_effect = Exception("401 Unauthorized")
        with patch("razor.providers.llm.openai._OPENAI_SDK", False), \
             patch("razor.providers.llm.openai._HTTPX_OK", True), \
             patch("razor.providers.llm.openai.httpx.post", return_value=mock_resp):
            p._client = None
            with pytest.raises(Exception, match="401"):
                p.call(prompt="hello")

    def test_call_sdk_path(self):
        p = OpenAIProvider(api_key="sk-test", model="gpt-4o")
        mock_client = MagicMock()
        mock_usage = MagicMock()
        mock_usage.prompt_tokens = 20
        mock_usage.completion_tokens = 10
        mock_message = MagicMock()
        mock_message.content = "SDK response"
        mock_choice = MagicMock()
        mock_choice.message = mock_message
        mock_response = MagicMock()
        mock_response.choices = [mock_choice]
        mock_response.usage = mock_usage
        mock_response.model = "gpt-4o"
        mock_client.chat.completions.create.return_value = mock_response
        p._client = mock_client
        result = p.call(prompt="test prompt")
        mock_client.chat.completions.create.assert_called_once()
        assert result["choices"][0]["message"]["content"] == "SDK response"
        assert result["usage"]["input_tokens"] == 20
        assert result["usage"]["output_tokens"] == 10

    def test_call_respects_max_tokens_kwarg(self):
        p = OpenAIProvider(api_key="sk-test", model="gpt-4o")
        mock_client = MagicMock()
        mock_usage = MagicMock()
        mock_usage.prompt_tokens = 1
        mock_usage.completion_tokens = 1
        mock_message = MagicMock()
        mock_message.content = "ok"
        mock_choice = MagicMock()
        mock_choice.message = mock_message
        mock_resp = MagicMock()
        mock_resp.choices = [mock_choice]
        mock_resp.usage = mock_usage
        mock_resp.model = "gpt-4o"
        mock_client.chat.completions.create.return_value = mock_resp
        p._client = mock_client
        p.call(prompt="hi", output_tokens=100)
        call_kwargs = mock_client.chat.completions.create.call_args[1]
        assert call_kwargs["max_tokens"] == 100


# ---------------------------------------------------------------------------
# 5. Anthropic Provider Adapter
# ---------------------------------------------------------------------------
class TestAnthropicProvider:
    def test_properties(self):
        p = AnthropicProvider(api_key="sk-ant-test", model="claude-3-5-sonnet")
        assert p.name == "anthropic"
        assert p.kind == "llm"
        assert p.model == "claude-3-5-sonnet"
        assert p.priority == 3
        assert p.cost_per_1k_tokens_usd == 3.0
        assert p.intelligence_score == 0.96
        assert p.supports_tools is True

    def test_custom_provider_name(self):
        p = AnthropicProvider(api_key="key", provider_name="freemodel-claude")
        assert p.name == "freemodel-claude"

    def test_custom_priority_and_cost(self):
        p = AnthropicProvider(api_key="key", priority=1, cost_per_1k_tokens=0.0)
        assert p.priority == 1
        assert p.cost_per_1k_tokens_usd == 0.0

    def test_is_available_with_key(self):
        p = AnthropicProvider(api_key="sk-ant")
        assert p.is_available() is True

    def test_is_available_without_key(self):
        p = AnthropicProvider(api_key="")
        assert p.is_available() is False

    def test_call_raises_without_sdk_or_httpx(self):
        p = AnthropicProvider(api_key="")
        with patch("razor.providers.llm.anthropic._ANTHROPIC_SDK", False), \
             patch("razor.providers.llm.anthropic._HTTPX_OK", False):
            with pytest.raises(RuntimeError, match="no SDK or httpx"):
                p.call(prompt="hello")

    def test_call_via_httpx(self):
        p = AnthropicProvider(api_key="sk-ant", model="claude-3-5-sonnet")
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "content": [{"text": "Anthropic response"}],
            "usage": {"input_tokens": 15, "output_tokens": 8},
            "model": "claude-3-5-sonnet",
        }
        mock_resp.raise_for_status = MagicMock()
        with patch("razor.providers.llm.anthropic._ANTHROPIC_SDK", False), \
             patch("razor.providers.llm.anthropic._HTTPX_OK", True), \
             patch("razor.providers.llm.anthropic.httpx.post", return_value=mock_resp) as mock_post:
            p._client = None
            result = p.call(prompt="hello", system="Be concise")
            mock_post.assert_called_once()
            # Check Anthropic-specific URL and headers
            call_args = mock_post.call_args
            url = call_args[0][0]
            assert "/v1/messages" in url
            headers = call_args[1]["headers"]
            assert "x-api-key" in headers
            assert headers["anthropic-version"] == "2023-06-01"
            assert result["choices"][0]["message"]["content"] == "Anthropic response"
            assert result["usage"]["input_tokens"] == 15

    def test_call_custom_base_url(self):
        p = AnthropicProvider(
            api_key="sk-ant",
            base_url="https://custom.api.com",
            model="claude-3-5-sonnet",
        )
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "content": [{"text": "custom"}],
            "usage": {"input_tokens": 5, "output_tokens": 3},
            "model": "claude-3-5-sonnet",
        }
        mock_resp.raise_for_status = MagicMock()
        with patch("razor.providers.llm.anthropic._ANTHROPIC_SDK", False), \
             patch("razor.providers.llm.anthropic._HTTPX_OK", True), \
             patch("razor.providers.llm.anthropic.httpx.post", return_value=mock_resp) as mock_post:
            p._client = None
            p.call(prompt="hi")
            url = mock_post.call_args[0][0]
            assert url.startswith("https://custom.api.com")

    def test_call_sdk_path(self):
        p = AnthropicProvider(api_key="sk-ant", model="claude-3-5-sonnet")
        mock_client = MagicMock()
        mock_content = MagicMock()
        mock_content.text = "SDK anthropic response"
        mock_usage = MagicMock()
        mock_usage.input_tokens = 30
        mock_usage.output_tokens = 15
        mock_response = MagicMock()
        mock_response.content = [mock_content]
        mock_response.usage = mock_usage
        mock_response.model = "claude-3-5-sonnet"
        mock_client.messages.create.return_value = mock_response
        p._client = mock_client
        result = p.call(prompt="test", system="You are helpful")
        # Verify Anthropic SDK call format (not OpenAI format)
        mock_client.messages.create.assert_called_once()
        call_kwargs = mock_client.messages.create.call_args[1]
        assert call_kwargs["model"] == "claude-3-5-sonnet"
        assert call_kwargs["system"] == "You are helpful"
        assert call_kwargs["messages"] == [{"role": "user", "content": "test"}]
        assert result["usage"]["input_tokens"] == 30


# ---------------------------------------------------------------------------
# 6. OpenAI-Compatible Provider
# ---------------------------------------------------------------------------
class TestOpenAICompatibleProvider:
    def test_properties(self):
        p = OpenAICompatibleProvider(api_key="sk-test", model="gpt-4o", provider_name="custom")
        assert p.name == "custom"
        assert p.kind == "llm"
        assert p.model == "gpt-4o"
        assert p.supports_tools is True

    def test_is_free_property(self):
        p_free = OpenAICompatibleProvider(api_key="key", is_free=True)
        assert p_free.is_free is True
        assert p_free.priority == 2
        p_paid = OpenAICompatibleProvider(api_key="key", is_free=False, priority=5)
        assert p_paid.is_free is False
        assert p_paid.priority == 5

    def test_custom_base_url(self):
        p = OpenAICompatibleProvider(
            api_key="sk-test", base_url="https://my-api.example.com/v1", model="custom-model"
        )
        assert p._base_url == "https://my-api.example.com/v1"

    def test_call_via_httpx_with_custom_base_url(self):
        p = OpenAICompatibleProvider(
            api_key="sk-test",
            base_url="https://my-api.example.com/v1",
            model="custom-model",
            provider_name="my-provider",
        )
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "choices": [{"message": {"content": "custom endpoint response"}}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 6},
            "model": "custom-model",
        }
        mock_resp.raise_for_status = MagicMock()
        with patch("razor.providers.llm.openai_compat._OPENAI_SDK", False), \
             patch("razor.providers.llm.openai_compat._HTTPX_OK", True), \
             patch("razor.providers.llm.openai_compat.httpx.post", return_value=mock_resp) as mock_post:
            p._client = None
            result = p.call(prompt="test")
            url = mock_post.call_args[0][0]
            assert url == "https://my-api.example.com/v1/chat/completions"
            assert result["choices"][0]["message"]["content"] == "custom endpoint response"

    def test_call_via_httpx_default_url(self):
        p = OpenAICompatibleProvider(api_key="sk-test", model="gpt-4o")
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "choices": [{"message": {"content": "ok"}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            "model": "gpt-4o",
        }
        mock_resp.raise_for_status = MagicMock()
        with patch("razor.providers.llm.openai_compat._OPENAI_SDK", False), \
             patch("razor.providers.llm.openai_compat._HTTPX_OK", True), \
             patch("razor.providers.llm.openai_compat.httpx.post", return_value=mock_resp) as mock_post:
            p._client = None
            p.call(prompt="hi")
            url = mock_post.call_args[0][0]
            assert url == "https://api.openai.com/v1/chat/completions"

    def test_call_injects_auth_header(self):
        p = OpenAICompatibleProvider(api_key="sk-secret-key", model="gpt-4o")
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "choices": [{"message": {"content": "ok"}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            "model": "gpt-4o",
        }
        mock_resp.raise_for_status = MagicMock()
        with patch("razor.providers.llm.openai_compat._OPENAI_SDK", False), \
             patch("razor.providers.llm.openai_compat._HTTPX_OK", True), \
             patch("razor.providers.llm.openai_compat.httpx.post", return_value=mock_resp) as mock_post:
            p._client = None
            p.call(prompt="hi")
            headers = mock_post.call_args[1]["headers"]
            assert headers["Authorization"] == "Bearer sk-secret-key"

    def test_call_raises_without_sdk_or_httpx(self):
        with patch("razor.providers.llm.openai_compat._OPENAI_SDK", False), \
             patch("razor.providers.llm.openai_compat._HTTPX_OK", False):
            p = OpenAICompatibleProvider(api_key="sk-test")
            with pytest.raises(RuntimeError, match="no SDK or httpx"):
                p.call(prompt="hello")

    def test_call_sdk_path(self):
        p = OpenAICompatibleProvider(api_key="sk-test", model="gpt-4o")
        mock_client = MagicMock()
        mock_usage = MagicMock()
        mock_usage.prompt_tokens = 5
        mock_usage.completion_tokens = 3
        mock_message = MagicMock()
        mock_message.content = "SDK response"
        mock_choice = MagicMock()
        mock_choice.message = mock_message
        mock_response = MagicMock()
        mock_response.choices = [mock_choice]
        mock_response.usage = mock_usage
        mock_response.model = "gpt-4o"
        mock_client.chat.completions.create.return_value = mock_response
        p._client = mock_client
        result = p.call(prompt="test")
        assert result["choices"][0]["message"]["content"] == "SDK response"
        assert result["usage"]["input_tokens"] == 5
        assert result["usage"]["output_tokens"] == 3

    def test_base_url_trailing_slash_stripped(self):
        p = OpenAICompatibleProvider(
            api_key="sk-test", base_url="https://api.example.com/v1/", model="model"
        )
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "choices": [{"message": {"content": "ok"}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            "model": "model",
        }
        mock_resp.raise_for_status = MagicMock()
        with patch("razor.providers.llm.openai_compat._OPENAI_SDK", False), \
             patch("razor.providers.llm.openai_compat._HTTPX_OK", True), \
             patch("razor.providers.llm.openai_compat.httpx.post", return_value=mock_resp) as mock_post:
            p._client = None
            p.call(prompt="hi")
            url = mock_post.call_args[0][0]
            assert not url.endswith("//chat/completions")

    def test_call_passes_messages_directly(self):
        """When messages kwarg is provided, it should be used as-is."""
        p = OpenAICompatibleProvider(api_key="sk-test", model="gpt-4o")
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "choices": [{"message": {"content": "ok"}}],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            "model": "gpt-4o",
        }
        mock_resp.raise_for_status = MagicMock()
        custom_messages = [
            {"role": "system", "content": "You are a pirate"},
            {"role": "user", "content": "hello"},
        ]
        with patch("razor.providers.llm.openai_compat._OPENAI_SDK", False), \
             patch("razor.providers.llm.openai_compat._HTTPX_OK", True), \
             patch("razor.providers.llm.openai_compat.httpx.post", return_value=mock_resp) as mock_post:
            p._client = None
            p.call(messages=custom_messages)
            body = mock_post.call_args[1]["json"]
            assert body["messages"][0]["content"] == "You are a pirate"


# ---------------------------------------------------------------------------
# 7. Runtime State Machine
# ---------------------------------------------------------------------------
class TestExecutionState:
    def test_all_states_exist(self):
        expected = [
            "RECEIVED", "NORMALIZED", "RETRIEVED", "PLANNED",
            "POLICY_CHECKED", "BLOCKED", "RUNNING_PROCEDURAL",
            "RUNNING_AGENTIC", "RUNNING_HYBRID", "WAITING_SUBTASK",
            "VERIFYING", "REFLECTING", "CRYSTALLIZING", "COMPLETED",
            "FAILED", "PARTIAL", "ROLLED_BACK",
        ]
        for state_name in expected:
            assert hasattr(ExecutionState, state_name)

    def test_states_are_strings(self):
        assert ExecutionState.RECEIVED == "RECEIVED"
        assert ExecutionState.COMPLETED == "COMPLETED"
        assert ExecutionState.FAILED == "FAILED"

    def test_state_transitions_via_comparison(self):
        """Verify logical transition ordering."""
        states = list(ExecutionState)
        idx_received = states.index(ExecutionState.RECEIVED)
        idx_completed = states.index(ExecutionState.COMPLETED)
        assert idx_received < idx_completed

    def test_states_are_iterable(self):
        states = list(ExecutionState)
        assert len(states) >= 17

    def test_state_from_string(self):
        state = ExecutionState("BLOCKED")
        assert state == ExecutionState.BLOCKED

    def test_state_unique_values(self):
        values = [s.value for s in ExecutionState]
        assert len(values) == len(set(values))


# ---------------------------------------------------------------------------
# 8. Storage Backend
# ---------------------------------------------------------------------------
class TestStorageBackend:
    def test_sqlite_backend_init(self, tmp_path: Path):
        db_path = tmp_path / "test.db"
        backend = Backend(url=f"sqlite:///{db_path}")
        assert backend.kind == "sqlite"
        assert db_path.exists()

    def test_backend_default_url(self):
        backend = Backend()
        assert backend.kind == "sqlite"

    def test_postgres_requires_psycopg2(self):
        with patch.dict("sys.modules", {"psycopg2.pool": None}):
            with pytest.raises(RuntimeError, match="psycopg2"):
                Backend(url="postgres://localhost/test")

    def test_sqlite_write_and_read(self, tmp_path: Path):
        db_path = tmp_path / "test.db"
        backend = Backend(url=f"sqlite:///{db_path}")
        with backend.write() as conn:
            conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, val TEXT)")
            conn.execute("INSERT INTO items (val) VALUES (?)", ("test_val",))
        with backend.read() as conn:
            rows = conn.execute("SELECT val FROM items").fetchall()
            assert len(rows) == 1
            assert rows[0]["val"] == "test_val"

    def test_placeholder_sqlite(self, tmp_path: Path):
        db_path = tmp_path / "test.db"
        backend = Backend(url=f"sqlite:///{db_path}")
        assert backend.placeholder() == "?"


# ---------------------------------------------------------------------------
# 9. Tool Dispatcher
# ---------------------------------------------------------------------------
class TestToolDispatcher:
    def test_dispatch_existing_tool(self):
        reg = ToolRegistry()
        reg.register("echo", lambda text: text)
        dispatcher = ToolDispatcher(reg)
        result = dispatcher.call("echo", {"text": "hello"})
        assert result["status"] == "ok"
        assert result["result"] == "hello"

    def test_dispatch_missing_tool(self):
        reg = ToolRegistry()
        dispatcher = ToolDispatcher(reg)
        result = dispatcher.call("nonexistent", {})
        assert result["status"] == "error"
        assert "not found" in result["error"]

    def test_dispatch_tool_error(self):
        reg = ToolRegistry()
        reg.register("fail", lambda: (_ for _ in ()).throw(ValueError("boom")))
        dispatcher = ToolDispatcher(reg)
        result = dispatcher.call("fail", {})
        assert result["status"] == "error"
        assert "boom" in result["error"]

    def test_dispatch_multiple_tools(self):
        reg = ToolRegistry()
        reg.register("add", lambda a, b: a + b)
        reg.register("multiply", lambda a, b: a * b)
        dispatcher = ToolDispatcher(reg)
        assert dispatcher.call("add", {"a": 2, "b": 3})["result"] == 5
        assert dispatcher.call("multiply", {"a": 4, "b": 5})["result"] == 20

    def test_dispatch_tool_with_exception(self):
        reg = ToolRegistry()
        reg.register("crash", lambda: 1 / 0)
        dispatcher = ToolDispatcher(reg)
        result = dispatcher.call("crash", {})
        assert result["status"] == "error"
        assert "division" in result["error"].lower()


# ---------------------------------------------------------------------------
# 10. Webhook Dispatcher
# ---------------------------------------------------------------------------
class TestWebhookDispatcher:
    def test_sign_payload(self):
        sig = sign_payload("secret123", b"hello")
        assert isinstance(sig, str)
        assert len(sig) == 64  # SHA256 hex digest

    def test_sign_payload_deterministic(self):
        sig1 = sign_payload("key", b"data")
        sig2 = sign_payload("key", b"data")
        assert sig1 == sig2

    def test_sign_payload_different_keys(self):
        sig1 = sign_payload("key1", b"data")
        sig2 = sign_payload("key2", b"data")
        assert sig1 != sig2

    def test_dispatch_success(self):
        dispatcher = WebhookDispatcher(max_retries=1, base_delay=0.01)
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        with patch("razor.webhooks.dispatcher.httpx.post", return_value=mock_resp):
            result = dispatcher.dispatch(
                url="https://example.com/hook",
                secret="mysecret",
                event="task.completed",
                payload={"task_id": "123"},
            )
            assert result["delivered"] is True
            assert len(result["attempts"]) == 1
            assert result["attempts"][0]["status"] == 200

    def test_dispatch_checks_headers(self):
        dispatcher = WebhookDispatcher(max_retries=1, base_delay=0.01)
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        with patch("razor.webhooks.dispatcher.httpx.post", return_value=mock_resp) as mock_post:
            dispatcher.dispatch(
                url="https://example.com/hook",
                secret="mysecret",
                event="test.event",
                payload={"key": "val"},
            )
            headers = mock_post.call_args[1]["headers"]
            assert headers["X-Razor-Event"] == "test.event"
            assert headers["X-Razor-Signature"].startswith("sha256=")
            assert headers["Content-Type"] == "application/json"

    def test_dispatch_retries_on_failure(self):
        dispatcher = WebhookDispatcher(max_retries=3, base_delay=0.01)
        fail_resp = MagicMock()
        fail_resp.status_code = 500
        success_resp = MagicMock()
        success_resp.status_code = 200
        with patch("razor.webhooks.dispatcher.httpx.post", side_effect=[fail_resp, success_resp]), \
             patch("razor.webhooks.dispatcher.time.sleep"):
            result = dispatcher.dispatch(
                url="https://example.com/hook",
                secret="key",
                event="retry.test",
                payload={},
            )
            assert result["delivered"] is True
            assert len(result["attempts"]) == 2

    def test_dispatch_all_retries_fail(self):
        dispatcher = WebhookDispatcher(max_retries=2, base_delay=0.01)
        fail_resp = MagicMock()
        fail_resp.status_code = 500
        with patch("razor.webhooks.dispatcher.httpx.post", return_value=fail_resp), \
             patch("razor.webhooks.dispatcher.time.sleep"):
            result = dispatcher.dispatch(
                url="https://example.com/hook",
                secret="key",
                event="fail.test",
                payload={},
            )
            assert result["delivered"] is False
            assert len(result["attempts"]) == 2

    def test_dispatch_exception_retries(self):
        dispatcher = WebhookDispatcher(max_retries=2, base_delay=0.01)
        with patch("razor.webhooks.dispatcher.httpx.post", side_effect=ConnectionError("refused")), \
             patch("razor.webhooks.dispatcher.time.sleep"):
            result = dispatcher.dispatch(
                url="https://example.com/hook",
                secret="key",
                event="conn.error",
                payload={},
            )
            assert result["delivered"] is False
            assert len(result["attempts"]) == 2
            assert "error" in result["attempts"][0]

    def test_dispatch_empty_payload(self):
        dispatcher = WebhookDispatcher(max_retries=1, base_delay=0.01)
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        with patch("razor.webhooks.dispatcher.httpx.post", return_value=mock_resp) as mock_post:
            result = dispatcher.dispatch(
                url="https://example.com/hook",
                secret="key",
                event="empty",
                payload={},
            )
            assert result["delivered"] is True
            body = mock_post.call_args[1]["content"]
            import json
            parsed = json.loads(body)
            assert parsed["event"] == "empty"
            assert parsed["payload"] == {}

    def test_dispatch_with_non_string_in_payload(self):
        """Ensure default=str serialization handles non-string types."""
        dispatcher = WebhookDispatcher(max_retries=1, base_delay=0.01)
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        with patch("razor.webhooks.dispatcher.httpx.post", return_value=mock_resp) as mock_post:
            result = dispatcher.dispatch(
                url="https://example.com/hook",
                secret="key",
                event="mixed",
                payload={"id": 42, "data": {"nested": True}},
            )
            assert result["delivered"] is True
            import json
            parsed = json.loads(mock_post.call_args[1]["content"])
            assert parsed["payload"]["id"] == 42

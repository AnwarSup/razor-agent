"""Tests for razor.notifications.base — adapter contract primitives."""

from __future__ import annotations

import pytest
from razor.notifications.base import BaseNotificationAdapter, NotificationResult


class TestNotificationResult:
    """NotificationResult dataclass behavior."""

    def test_minimal_result(self):
        r = NotificationResult(success=True, platform="telegram")
        assert r.success is True
        assert r.platform == "telegram"
        assert r.detail == ""
        assert r.raw == {}

    def test_full_result(self):
        raw = {"ok": True, "message_id": 123}
        r = NotificationResult(success=True, platform="telegram", detail="sent", raw=raw)
        assert r.detail == "sent"
        assert r.raw == raw

    def test_raw_default_is_not_shared(self):
        r1 = NotificationResult(success=True, platform="a")
        r2 = NotificationResult(success=True, platform="b")
        r1.raw["x"] = 1
        assert r2.raw == {}

    def test_failure_result(self):
        r = NotificationResult(success=False, platform="wecom", detail="missing config", raw={"error": "x"})
        assert r.success is False
        assert r.detail == "missing config"
        assert r.raw["error"] == "x"


class TestBaseNotificationAdapter:
    """Base adapter contract tests."""

    def test_default_platform(self):
        assert BaseNotificationAdapter.platform == "generic"

    def test_send_raises_not_implemented(self):
        with pytest.raises(NotImplementedError):
            BaseNotificationAdapter.send("hello")

    def test_send_accepts_target_and_kwargs_signature(self):
        class DummyAdapter(BaseNotificationAdapter):
            platform = "dummy"

            @classmethod
            def send(cls, message: str, *, target: str | None = None, **kwargs):
                return NotificationResult(True, cls.platform, f"{message}:{target}:{kwargs.get('x')}")

        r = DummyAdapter.send("hello", target="user1", x=42)
        assert r.success is True
        assert r.platform == "dummy"
        assert r.detail == "hello:user1:42"

    def test_check_config_default(self):
        configured, message = BaseNotificationAdapter.check_config()
        assert configured is False
        assert message == "Not implemented"

    def test_subclass_check_config_override(self):
        class ConfiguredAdapter(BaseNotificationAdapter):
            platform = "configured"

            @classmethod
            def send(cls, message: str, *, target: str | None = None, **kwargs):
                return NotificationResult(True, cls.platform)

            @classmethod
            def check_config(cls):
                return True, "OK"

        configured, message = ConfiguredAdapter.check_config()
        assert configured is True
        assert message == "OK"

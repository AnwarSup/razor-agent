"""Tests for Razor Agent notification adapters.

Uses httpx mocks and monkeypatching to test without real API calls.
"""

from __future__ import annotations

import json
from unittest.mock import ANY, MagicMock, patch

import pytest

from razor.notifications.base import NotificationResult
from razor.notifications.telegram import TelegramAdapter
from razor.notifications.whatsapp import WhatsAppAdapter
from razor.notifications.wecom import WeComAdapter
from razor.notifications.dispatch import send_message, notify, list_configured


# =============================================================================
# Telegram Adapter
# =============================================================================

class TestTelegramAdapter:
    def test_missing_token(self):
        """Should return failure if TELEGRAM_BOT_TOKEN not set."""
        with patch.dict("os.environ", {}, clear=True):
            result = TelegramAdapter.send("hello", chat_id="123456")
            assert not result.success
            assert "TELEGRAM_BOT_TOKEN" in result.detail

    def test_success(self):
        """Should return success for 200 OK response."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"ok": True, "result": {"message_id": 42}}

        with patch("httpx.Client") as MockClient:
            MockClient.return_value.__enter__.return_value.post.return_value = mock_response
            with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "test:token"}):
                result = TelegramAdapter.send("hello", target="123456")

        assert result.success
        assert "123456" in result.detail

    def test_failure_api_error(self):
        """Should handle API error responses."""
        mock_response = MagicMock()
        mock_response.status_code = 400
        mock_response.json.return_value = {"ok": False, "description": "Bad Request: chat not found"}

        with patch("httpx.Client") as MockClient:
            MockClient.return_value.__enter__.return_value.post.return_value = mock_response
            with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "test:token"}):
                result = TelegramAdapter.send("hello", target="-999999")

        assert not result.success
        assert "chat not found" in result.detail


# =============================================================================
# WhatsApp Adapter
# =============================================================================

class TestWhatsAppAdapter:
    def test_missing_config(self):
        """Should fail if env vars missing."""
        with patch.dict("os.environ", {}, clear=True):
            result = WhatsAppAdapter.send("hello", to="+628123456789")
            assert not result.success
            assert "WHATSAPP_API_TOKEN" in result.detail

    def test_success(self):
        """Should send via Meta Cloud API."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"messaging_product": "whatsapp", "messages": [{"id": "wamid.test"}]}

        with patch("httpx.Client") as MockClient:
            MockClient.return_value.__enter__.return_value.post.return_value = mock_response
            with patch.dict("os.environ", {
                "WHATSAPP_API_TOKEN": "test-token",
                "WHATSAPP_PHONE_NUMBER": "1234567890",
            }):
                result = WhatsAppAdapter.send("hello", to="+628123456789")

        assert result.success
        assert "+628123456789" in result.detail


# =============================================================================
# WeChat Work (WeCom) Adapter
# =============================================================================

class TestWeComAdapter:
    def test_no_config(self):
        """Should fail if nothing configured."""
        with patch.dict("os.environ", {}, clear=True):
            result = WeComAdapter.send("hello")
            assert not result.success
            assert "WECOM" in result.detail

    def test_webhook_success(self):
        """Webhook mode: success on errcode=0."""
        mock_response = MagicMock()
        mock_response.json.return_value = {"errcode": 0, "errmsg": "ok"}

        with patch("httpx.Client") as MockClient:
            MockClient.return_value.__enter__.return_value.post.return_value = mock_response
            url = "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=test-key"
            with patch.dict("os.environ", {"WECOM_WEBHOOK_URL": url}):
                result = WeComAdapter.send("hello")

        assert result.success
        assert "webhook" in result.detail


# =============================================================================
# Dispatch
# =============================================================================

class TestDispatch:
    def test_send_message_unknown_platform(self):
        """Should error for unknown platform."""
        result = send_message("unknown-platform", "test")
        assert not result.success
        assert "Unknown platform" in result.detail

    def test_send_message_compound_target(self):
        """Compound target 'telegram:TARGET' should parse correctly."""
        with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "test:token"}):
            with patch("httpx.Client") as MockClient:
                mock = MagicMock()
                mock.status_code = 200
                mock.json.return_value = {"ok": True, "result": {"message_id": 1}}
                MockClient.return_value.__enter__.return_value.post.return_value = mock

                result = send_message("telegram:123456", "hello")
                assert result.success
                assert "123456" in result.detail

    def test_notify_only_configured(self):
        """notify() should skip unconfigured platforms."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"ok": True, "result": {"message_id": 1}}

        with patch("httpx.Client") as MockClient:
            MockClient.return_value.__enter__.return_value.post.return_value = mock_response
            with patch.dict("os.environ", {"TELEGRAM_BOT_TOKEN": "test:token"}):
                results = notify("hello everyone")

        # At least one result (telegram, since it's configured)
        assert len(results) >= 1
        assert any(r.platform == "telegram" for r in results)

    def test_list_configured(self):
        """list_configured() should report platform config status."""
        with patch.dict("os.environ", {}, clear=True):
            status = list_configured()
            assert "telegram" in status
            assert "whatsapp" in status
            assert "wecom" in status
            # All should be False since no env vars set
            assert not any(status.values())

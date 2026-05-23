"""Tests for gateway platform adapters — base and message parsing."""
import pytest
from unittest.mock import MagicMock, patch

from razor.gateway.platforms.base import (
    BasePlatform,
    PlatformMessage,
    PlatformResponse,
)


class TestPlatformMessage:
    def test_basic_message(self):
        msg = PlatformMessage(platform="telegram", chat_id="123", text="hello")
        assert msg.platform == "telegram"
        assert msg.text == "hello"
        assert not msg.is_command

    def test_command_detection(self):
        msg = PlatformMessage(platform="telegram", chat_id="123", text="/help")
        assert msg.is_command
        assert msg.command == "help"
        assert msg.command_args == ""

    def test_command_with_args(self):
        msg = PlatformMessage(platform="telegram", chat_id="123", text="/search python tutorial")
        assert msg.is_command
        assert msg.command == "search"
        assert msg.command_args == "python tutorial"

    def test_command_with_bot_mention(self):
        msg = PlatformMessage(platform="telegram", chat_id="123", text="/help@mybot")
        assert msg.is_command
        assert msg.command == "help"

    def test_non_command(self):
        msg = PlatformMessage(platform="telegram", chat_id="123", text="just a message")
        assert not msg.is_command
        assert msg.command is None
        assert msg.command_args == ""


class TestPlatformResponse:
    def test_basic_response(self):
        resp = PlatformResponse(text="hello back")
        assert resp.text == "hello back"
        assert resp.parse_mode is None
        assert resp.buttons == []

    def test_response_with_buttons(self):
        buttons = [[{"text": "OK", "callback_data": "ok"}, {"text": "Cancel", "callback_data": "cancel"}]]
        resp = PlatformResponse(text="Choose:", buttons=buttons)
        assert len(resp.buttons) == 1
        assert len(resp.buttons[0]) == 2


class TestBasePlatform:
    """Test the abstract base platform via a mock implementation."""

    def _make_platform(self):
        class MockPlatform(BasePlatform):
            platform_name = "mock"

            def connect(self):
                self._connected = True
                return True

            def disconnect(self):
                self._connected = False

            def send(self, chat_id, response, thread_id=None):
                return True

            def poll(self, timeout=30.0):
                return []

        return MockPlatform()

    def test_connect_disconnect(self):
        p = self._make_platform()
        assert not p.is_connected
        p.connect()
        assert p.is_connected
        p.disconnect()
        assert not p.is_connected

    def test_set_handler(self):
        p = self._make_platform()
        handler = MagicMock()
        p.set_handler(handler)
        assert p._handler is handler

    def test_register_command(self):
        p = self._make_platform()
        handler = MagicMock()
        p.register_command("help", handler)
        assert "help" in p._command_handlers

    def test_process_message_command(self):
        p = self._make_platform()
        handler = MagicMock(return_value=PlatformResponse(text="help text"))
        p.register_command("help", handler)

        msg = PlatformMessage(platform="mock", chat_id="1", text="/help")
        result = p.process_message(msg)
        assert result is not None
        assert result.text == "help text"
        handler.assert_called_once_with(msg)

    def test_process_message_default_handler(self):
        p = self._make_platform()
        handler = MagicMock(return_value=PlatformResponse(text="response"))
        p.set_handler(handler)

        msg = PlatformMessage(platform="mock", chat_id="1", text="hello")
        result = p.process_message(msg)
        assert result is not None
        assert result.text == "response"

    def test_process_message_no_handler(self):
        p = self._make_platform()
        msg = PlatformMessage(platform="mock", chat_id="1", text="hello")
        result = p.process_message(msg)
        assert result is None

    def test_status(self):
        p = self._make_platform()
        p.connect()
        p.register_command("test", MagicMock())
        status = p.status()
        assert status["platform"] == "mock"
        assert status["connected"] is True
        assert "test" in status["commands"]


class TestTelegramPlatform:
    """Test Telegram adapter with mocked httpx."""

    def _make_telegram(self, token="test:token"):
        from razor.gateway.platforms.telegram import TelegramPlatform
        return TelegramPlatform({"bot_token": token})

    def test_no_token_connect_fails(self):
        from razor.gateway.platforms.telegram import TelegramPlatform
        p = TelegramPlatform({})
        assert p.connect() is False
        assert not p.is_connected

    @patch("httpx.Client")
    def test_connect_success(self, MockClient):
        mock_client = MagicMock()
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"ok": True, "result": {"id": 123, "username": "testbot"}}
        mock_client.get.return_value = mock_resp
        MockClient.return_value = mock_client

        p = self._make_telegram()
        assert p.connect() is True
        assert p.is_connected

    @patch("httpx.Client")
    def test_connect_failure(self, MockClient):
        mock_client = MagicMock()
        mock_resp = MagicMock()
        mock_resp.json.return_value = {"ok": False, "description": "Unauthorized"}
        mock_client.get.return_value = mock_resp
        MockClient.return_value = mock_client

        p = self._make_telegram()
        assert p.connect() is False

    @patch("httpx.Client")
    def test_poll_messages(self, MockClient):
        mock_client = MagicMock()
        # First call: getMe, second call: getUpdates
        me_resp = MagicMock()
        me_resp.json.return_value = {"ok": True, "result": {"id": 123, "username": "bot"}}
        update_resp = MagicMock()
        update_resp.json.return_value = {
            "ok": True,
            "result": [
                {
                    "update_id": 1,
                    "message": {
                        "message_id": 100,
                        "from": {"id": 456, "username": "user1"},
                        "chat": {"id": 789},
                        "text": "hello",
                        "date": 1000000,
                    },
                }
            ],
        }
        mock_client.get.side_effect = [me_resp, update_resp]
        MockClient.return_value = mock_client

        p = self._make_telegram()
        p.connect()
        messages = p.poll(timeout=5.0)

        assert len(messages) == 1
        assert messages[0].text == "hello"
        assert messages[0].chat_id == "789"
        assert messages[0].user_id == "456"
        assert messages[0].username == "user1"

    @patch("httpx.Client")
    def test_send_message(self, MockClient):
        mock_client = MagicMock()
        me_resp = MagicMock()
        me_resp.json.return_value = {"ok": True, "result": {"id": 123}}
        send_resp = MagicMock()
        send_resp.json.return_value = {"ok": True, "result": {"message_id": 500}}
        mock_client.get.return_value = me_resp
        mock_client.post.return_value = send_resp
        MockClient.return_value = mock_client

        p = self._make_telegram()
        p.connect()

        response = PlatformResponse(text="hello back")
        result = p.send("789", response)
        assert result is True

    @patch("httpx.Client")
    def test_allowed_users_filter(self, MockClient):
        mock_client = MagicMock()
        me_resp = MagicMock()
        me_resp.json.return_value = {"ok": True, "result": {"id": 123}}
        update_resp = MagicMock()
        update_resp.json.return_value = {
            "ok": True,
            "result": [
                {
                    "update_id": 1,
                    "message": {"message_id": 1, "from": {"id": 111, "username": "allowed"}, "chat": {"id": 1}, "text": "hi", "date": 1},
                },
                {
                    "update_id": 2,
                    "message": {"message_id": 2, "from": {"id": 999, "username": "blocked"}, "chat": {"id": 1}, "text": "blocked", "date": 1},
                },
            ],
        }
        mock_client.get.side_effect = [me_resp, update_resp]
        MockClient.return_value = mock_client

        p = self._make_telegram()
        p._allowed_users = {"111"}
        p.connect()
        messages = p.poll(timeout=5.0)

        assert len(messages) == 1
        assert messages[0].username == "allowed"

    @patch("httpx.Client")
    def test_typing_indicator(self, MockClient):
        mock_client = MagicMock()
        MockClient.return_value = mock_client

        p = self._make_telegram()
        p._client = mock_client
        result = p.send_typing("123")
        assert result is True

    def test_send_message_blocks_non_allowed_chat(self):
        p = self._make_telegram()
        p._client = MagicMock()
        p._allowed_chats = {"allowed"}
        assert p.send("blocked", PlatformResponse(text="hello")) is False


class TestDiscordPlatform:
    def _make_discord(self):
        from razor.gateway.platforms.discord import DiscordPlatform
        return DiscordPlatform({"bot_token": "test_token"})

    def test_no_token_connect_fails(self):
        from razor.gateway.platforms.discord import DiscordPlatform
        p = DiscordPlatform({})
        assert p.connect() is False

    @patch("httpx.Client")
    def test_connect_success(self, MockClient):
        mock_client = MagicMock()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"id": "123", "username": "testbot", "discriminator": "0001"}
        mock_client.get.return_value = mock_resp
        MockClient.return_value = mock_client

        p = self._make_discord()
        assert p.connect() is True
        assert p.is_connected

    @patch("httpx.Client")
    def test_connect_failure(self, MockClient):
        mock_client = MagicMock()
        mock_resp = MagicMock()
        mock_resp.status_code = 401
        mock_resp.text = "Unauthorized"
        mock_client.get.return_value = mock_resp
        MockClient.return_value = mock_client

        p = self._make_discord()
        assert p.connect() is False

    @patch("httpx.Client")
    def test_send_message(self, MockClient):
        mock_client = MagicMock()
        me_resp = MagicMock()
        me_resp.status_code = 200
        me_resp.json.return_value = {"id": "123", "username": "bot"}
        send_resp = MagicMock()
        send_resp.status_code = 200
        mock_client.get.return_value = me_resp
        mock_client.post.return_value = send_resp
        MockClient.return_value = mock_client

        p = self._make_discord()
        p.connect()
        result = p.send("456", PlatformResponse(text="hello"))
        assert result is True

    def test_send_message_blocks_non_allowed_channel(self):
        p = self._make_discord()
        p._client = MagicMock()
        p._allowed_channels = {"allowed"}
        assert p.send("blocked", PlatformResponse(text="hello")) is False

    def test_poll_bootstraps_existing_messages_by_default(self):
        mock_client = MagicMock()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = [
            {"id": "102", "channel_id": "456", "content": "new", "author": {"id": "u2", "username": "alice"}},
            {"id": "101", "channel_id": "456", "content": "old", "author": {"id": "u1", "username": "bob"}},
        ]
        mock_client.get.return_value = mock_resp

        from razor.gateway.platforms.discord import DiscordPlatform
        p = DiscordPlatform({"bot_token": "test_token", "poll_channels": ["456"]})
        p._client = mock_client
        p._connected = True

        assert p.poll(timeout=5.0) == []
        assert p._last_message_ids["456"] == "102"

    def test_poll_messages_from_configured_channels(self):
        mock_client = MagicMock()
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        # Discord returns newest first.
        mock_resp.json.return_value = [
            {"id": "102", "channel_id": "456", "content": "new", "author": {"id": "u2", "username": "alice"}},
            {"id": "101", "channel_id": "456", "content": "old", "author": {"id": "u1", "username": "bob"}},
        ]
        mock_client.get.return_value = mock_resp

        from razor.gateway.platforms.discord import DiscordPlatform
        p = DiscordPlatform({"bot_token": "test_token", "poll_channels": ["456"], "bootstrap_existing": False})
        p._client = mock_client
        p._connected = True

        messages = p.poll(timeout=5.0)

        assert [m.text for m in messages] == ["old", "new"]
        assert messages[0].platform == "discord"
        assert messages[0].chat_id == "456"
        assert p._last_message_ids["456"] == "102"

        mock_client.get.assert_called_once()
        _, kwargs = mock_client.get.call_args
        assert kwargs["params"]["limit"] == 20

    def test_poll_uses_after_cursor_on_second_call(self):
        mock_client = MagicMock()
        first = MagicMock(status_code=200)
        first.json.return_value = [
            {"id": "101", "channel_id": "456", "content": "hello", "author": {"id": "u1", "username": "bob"}},
        ]
        second = MagicMock(status_code=200)
        second.json.return_value = []
        mock_client.get.side_effect = [first, second]

        from razor.gateway.platforms.discord import DiscordPlatform
        p = DiscordPlatform({"bot_token": "test_token", "poll_channels": ["456"], "bootstrap_existing": False})
        p._client = mock_client
        p._connected = True

        assert len(p.poll()) == 1
        assert p.poll() == []

        _, kwargs = mock_client.get.call_args
        assert kwargs["params"]["after"] == "101"

    def test_parse_message_filters_bot_and_allowed_channels(self):
        from razor.gateway.platforms.discord import DiscordPlatform
        p = DiscordPlatform({"bot_token": "test_token", "allowed_channels": ["456"]})
        assert p._parse_message({"id": "1", "channel_id": "456", "content": "bot", "author": {"bot": True}}) is None
        assert p._parse_message({"id": "2", "channel_id": "999", "content": "wrong", "author": {"id": "u"}}) is None
        ok = p._parse_message({"id": "3", "channel_id": "456", "content": "ok", "author": {"id": "u", "username": "a"}})
        assert ok is not None
        assert ok.text == "ok"

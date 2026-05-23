"""Tests for gateway runner — orchestration, built-in commands."""
import pytest
from unittest.mock import MagicMock, patch
from collections import deque

from razor.gateway.runner import GatewayRunner
from razor.gateway.conversation import ConversationManager, ConversationSession
from razor.gateway.platforms.base import BasePlatform, PlatformMessage, PlatformResponse
from razor.persona.identity import Identity


class MockPlatform(BasePlatform):
    platform_name = "mock"

    def __init__(self):
        super().__init__({})
        self._messages = []
        self._sent = []

    def connect(self):
        self._connected = True
        return True

    def disconnect(self):
        self._connected = False

    def send(self, chat_id, response, thread_id=None):
        self._sent.append((chat_id, response, thread_id))
        return True

    def poll(self, timeout=30.0):
        msgs = self._messages[:]
        self._messages.clear()
        return msgs

    def inject_message(self, msg):
        self._messages.append(msg)


class TestGatewayRunner:
    def _make_runner(self, with_engine=False):
        identity = Identity(name="TestRazor", tone="direct")
        conversations = ConversationManager()
        runner = GatewayRunner(
            engine=None,
            identity=identity,
            conversation_manager=conversations,
        )
        if with_engine:
            mock_engine = MagicMock()
            mock_result = MagicMock()
            mock_result.summary = "engine response"
            mock_engine.run.return_value = mock_result
            runner.engine = mock_engine
            runner.set_executor(lambda inp, sys, ctx: "executed: " + inp)
        return runner

    def test_register_platform(self):
        runner = self._make_runner()
        platform = MockPlatform()
        runner.register_platform(platform)
        assert "mock" in runner._platforms

    def test_builtin_commands_registered(self):
        runner = self._make_runner()
        platform = MockPlatform()
        runner.register_platform(platform)
        assert "help" in platform._command_handlers
        assert "start" in platform._command_handlers
        assert "new" in platform._command_handlers
        assert "status" in platform._command_handlers
        assert "persona" in platform._command_handlers

    def test_cmd_help(self):
        runner = self._make_runner()
        platform = MockPlatform()
        runner.register_platform(platform)

        msg = PlatformMessage(platform="mock", chat_id="1", text="/help")
        session = ConversationSession(session_id="mock:1", platform="mock", chat_id="1")
        resp = runner._cmd_help(msg, session)
        assert "TestRazor" in resp.text
        assert "/help" in resp.text

    def test_cmd_start(self):
        runner = self._make_runner()
        msg = PlatformMessage(platform="mock", chat_id="1", text="/start")
        session = ConversationSession(session_id="mock:1", platform="mock", chat_id="1")
        resp = runner._cmd_start(msg, session)
        assert "TestRazor" in resp.text

    def test_cmd_new_clears_session(self):
        runner = self._make_runner()
        session = ConversationSession(session_id="mock:1", platform="mock", chat_id="1")
        session.add_message("user", "hello")
        assert session.message_count == 1

        msg = PlatformMessage(platform="mock", chat_id="1", text="/new")
        resp = runner._cmd_new(msg, session)
        assert session.message_count == 0
        assert "Fresh" in resp.text

    def test_cmd_status(self):
        runner = self._make_runner()
        msg = PlatformMessage(platform="mock", chat_id="1", text="/status")
        session = ConversationSession(session_id="mock:1", platform="mock", chat_id="1")
        session.add_message("user", "test")
        resp = runner._cmd_status(msg, session)
        assert "Gateway Status" in resp.text
        assert "mock:1" in resp.text

    def test_cmd_persona(self):
        runner = self._make_runner()
        msg = PlatformMessage(platform="mock", chat_id="1", text="/persona")
        session = ConversationSession(session_id="mock:1", platform="mock", chat_id="1")
        resp = runner._cmd_persona(msg, session)
        assert "TestRazor" in resp.text
        assert "direct" in resp.text

    def test_process_incoming_command(self):
        runner = self._make_runner()
        platform = MockPlatform()
        runner.register_platform(platform)

        msg = PlatformMessage(platform="mock", chat_id="1", text="/help")
        runner._process_incoming(msg)

        assert len(platform._sent) == 1
        assert "TestRazor" in platform._sent[0][1].text

    def test_process_incoming_with_executor(self):
        runner = self._make_runner(with_engine=True)
        platform = MockPlatform()
        runner.register_platform(platform)

        msg = PlatformMessage(platform="mock", chat_id="1", text="do something")
        runner._process_incoming(msg)

        assert len(platform._sent) == 1
        assert "executed: do something" in platform._sent[0][1].text

    def test_process_incoming_no_engine_echo(self):
        runner = self._make_runner(with_engine=False)
        platform = MockPlatform()
        runner.register_platform(platform)

        msg = PlatformMessage(platform="mock", chat_id="1", text="hello")
        runner._process_incoming(msg)

        assert len(platform._sent) == 1
        assert "Received: hello" in platform._sent[0][1].text

    def test_session_created_on_message(self):
        runner = self._make_runner()
        platform = MockPlatform()
        runner.register_platform(platform)

        msg = PlatformMessage(platform="mock", chat_id="42", text="hi")
        runner._process_incoming(msg)

        session = runner.conversations.get("mock", "42")
        assert session is not None
        assert session.message_count >= 1  # user message recorded

    def test_status(self):
        runner = self._make_runner()
        platform = MockPlatform()
        runner.register_platform(platform)

        status = runner.status()
        assert status["identity"]["name"] == "TestRazor"
        assert "mock" in status["platforms"]

    def test_prompt_builder_integration(self):
        runner = self._make_runner()
        prompt = runner.prompt_builder.build()
        assert "TestRazor" in prompt
        assert "direct" in prompt

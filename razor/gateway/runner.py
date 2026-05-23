"""Gateway runner — orchestrates platform adapters and routes messages through Razor engine."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable

from razor.gateway.conversation import ConversationManager, ConversationSession
from razor.gateway.platforms.base import BasePlatform, PlatformMessage, PlatformResponse
from razor.persona.identity import Identity, default_identity
from razor.persona.prompt import SystemPromptBuilder

logger = logging.getLogger(__name__)

NL = "\n"


class GatewayRunner:
    """Main gateway orchestrator.

    Manages:
    - Platform adapter lifecycle (connect/disconnect)
    - Message routing through Razor execution engine
    - Conversation session management
    - System prompt generation from persona
    - Built-in commands (/help, /status, /new)
    """

    def __init__(
        self,
        engine: Any | None = None,
        identity: Identity | None = None,
        conversation_manager: ConversationManager | None = None,
    ):
        self.engine = engine
        self.identity = identity or default_identity()
        self.prompt_builder = SystemPromptBuilder(self.identity)
        self.conversations = conversation_manager or ConversationManager()

        self._platforms: dict[str, BasePlatform] = {}
        self._running = False
        self._poll_threads: dict[str, threading.Thread] = {}
        self._executor: Callable[[str, str, dict[str, Any]], str] | None = None

        # Register built-in commands
        self._builtin_commands: dict[str, Callable[[PlatformMessage, ConversationSession], PlatformResponse]] = {
            "help": self._cmd_help,
            "start": self._cmd_start,
            "new": self._cmd_new,
            "status": self._cmd_status,
            "persona": self._cmd_persona,
        }

    def register_platform(self, platform: BasePlatform) -> None:
        """Register a messaging platform adapter."""
        # Don't set _handle_message as the default handler to avoid recursion.
        # Message routing happens in _process_incoming directly.
        for cmd, handler in self._builtin_commands.items():
            platform.register_command(cmd, lambda msg, _h=handler: self._route_builtin(msg, _h))
        self._platforms[platform.platform_name] = platform
        logger.info("Gateway: registered platform '%s'", platform.platform_name)

    def set_executor(self, executor: Callable[[str, str, dict[str, Any]], str]) -> None:
        """Set the execution function that processes user messages.

        executor(user_input: str, system_prompt: str, context: dict) -> str
        """
        self._executor = executor

    def start(self, blocking: bool = True) -> None:
        """Start the gateway — connect all platforms and begin polling.

        Args:
            blocking: If True, blocks the calling thread. If False, starts in background.
        """
        if self._running:
            logger.warning("Gateway: already running")
            return

        self._running = True

        # Connect all platforms
        connected = 0
        for name, platform in self._platforms.items():
            try:
                if platform.connect():
                    connected += 1
                    logger.info("Gateway: platform '%s' connected", name)
                else:
                    logger.error("Gateway: platform '%s' failed to connect", name)
            except Exception as e:
                logger.error("Gateway: platform '%s' connect error: %s", name, e)

        if connected == 0:
            logger.error("Gateway: no platforms connected, aborting")
            self._running = False
            return

        # Start cleanup thread
        self._cleanup_thread = threading.Thread(
            target=self._cleanup_loop, daemon=True, name="gateway-cleanup"
        )
        self._cleanup_thread.start()

        logger.info(
            "Gateway: started with %d platform(s) — %s",
            connected,
            ", ".join(self._platforms.keys()),
        )

        if blocking:
            self._poll_loop()
        else:
            self._main_thread = threading.Thread(
                target=self._poll_loop, daemon=True, name="gateway-main"
            )
            self._main_thread.start()

    def stop(self) -> None:
        """Stop the gateway."""
        self._running = False
        for name, platform in self._platforms.items():
            try:
                platform.disconnect()
                logger.info("Gateway: platform '%s' disconnected", name)
            except Exception as e:
                logger.error("Gateway: platform '%s' disconnect error: %s", name, e)
        logger.info("Gateway: stopped")

    def status(self) -> dict[str, Any]:
        """Get gateway status."""
        return {
            "running": self._running,
            "identity": self.identity.describe(),
            "platforms": {name: p.status() for name, p in self._platforms.items()},
            "conversations": self.conversations.stats(),
        }

    def _poll_loop(self) -> None:
        """Main polling loop — poll all platforms sequentially."""
        while self._running:
            for name, platform in self._platforms.items():
                if not platform.is_connected:
                    continue

                try:
                    messages = platform.poll(timeout=5.0)
                    for msg in messages:
                        try:
                            self._process_incoming(msg)
                        except Exception as e:
                            logger.error("Gateway: error processing message from '%s': %s", name, e)
                except Exception as e:
                    logger.error("Gateway: poll error on '%s': %s", name, e)

            time.sleep(0.5)

    def _process_incoming(self, msg: PlatformMessage) -> None:
        """Process an incoming message through the pipeline."""
        session = self.conversations.get_or_create(
            platform=msg.platform,
            chat_id=msg.chat_id,
            thread_id=msg.thread_id,
        )

        session.add_message("user", msg.text, user_id=msg.user_id, username=msg.username)

        # Check for built-in commands directly (avoid recursion through platform.process_message)
        if msg.is_command and msg.command in self._builtin_commands:
            response = self._builtin_commands[msg.command](msg, session)
            if response:
                self._send_response(msg.platform, msg.chat_id, response, msg.thread_id)
                session.add_message("assistant", response.text)
            return

        # Execute through Razor engine
        response = self._execute_with_engine(msg, session)
        if response:
            self._send_response(msg.platform, msg.chat_id, response, msg.thread_id)
            session.add_message("assistant", response.text)

    def _execute_with_engine(self, msg: PlatformMessage, session: ConversationSession) -> PlatformResponse | None:
        """Execute a message through the Razor engine."""
        platform = self._platforms.get(msg.platform)
        if hasattr(platform, "send_typing"):
            platform.send_typing(msg.chat_id)

        system_prompt = self.prompt_builder.build(
            user_context="User: " + msg.username + " (platform: " + msg.platform + ")",
            runtime_context="Session: " + session.session_id + ", Messages: " + str(session.message_count),
        )

        if self._executor:
            try:
                context = {
                    "session_id": session.session_id,
                    "history": session.get_context_window(max_messages=20),
                    "platform": msg.platform,
                    "user_id": msg.user_id,
                    "username": msg.username,
                }
                result = self._executor(msg.text, system_prompt, context)
                return PlatformResponse(text=result)
            except Exception as e:
                logger.error("Gateway: executor error: %s", e)
                return PlatformResponse(text="Sorry, I encountered an error processing your request. Please try again.")

        # Fallback: echo mode
        return PlatformResponse(
            text="[Razor] Received: " + msg.text + "\n\n(No execution engine configured)"
        )

    def _send_response(
        self,
        platform_name: str,
        chat_id: str,
        response: PlatformResponse,
        thread_id: str | None = None,
    ) -> None:
        """Send a response through the appropriate platform."""
        platform = self._platforms.get(platform_name)
        if not platform:
            return

        try:
            platform.send(chat_id, response, thread_id)
        except Exception as e:
            logger.error("Gateway: send error on '%s': %s", platform_name, e)

    def _route_builtin(
        self,
        msg: PlatformMessage,
        handler: Callable[[PlatformMessage, ConversationSession], PlatformResponse],
    ) -> PlatformResponse | None:
        """Route a built-in command with session context."""
        session = self.conversations.get_or_create(
            platform=msg.platform,
            chat_id=msg.chat_id,
            thread_id=msg.thread_id,
        )
        return handler(msg, session)

    # === Built-in Commands ===

    def _cmd_help(self, msg: PlatformMessage, session: ConversationSession) -> PlatformResponse:
        idt = self.identity
        text = (
            "**" + idt.name + "** — " + idt.tagline + "\n\n"
            "Commands:\n"
            "/help — Show this message\n"
            "/start — Welcome message\n"
            "/new — Start a new conversation\n"
            "/status — Session and gateway status\n"
            "/persona — Show current persona\n\n"
            "Just send a message to execute a task!"
        )
        return PlatformResponse(text=text)

    def _cmd_start(self, msg: PlatformMessage, session: ConversationSession) -> PlatformResponse:
        idt = self.identity
        topics = ", ".join(idt.support_topics[:5])
        text = (
            "Hey! I'm **" + idt.name + "** — " + idt.tagline + ".\n\n"
            "I can help with: " + topics + ".\n\n"
            "Send me a task and I'll execute it. Use /help for commands."
        )
        return PlatformResponse(text=text)

    def _cmd_new(self, msg: PlatformMessage, session: ConversationSession) -> PlatformResponse:
        session.clear()
        return PlatformResponse(text="Fresh session started. What would you like to do?")

    def _cmd_status(self, msg: PlatformMessage, session: ConversationSession) -> PlatformResponse:
        stats = self.conversations.stats()
        platforms = ", ".join(stats["by_platform"].keys())
        text = (
            "**Gateway Status**\n"
            "Session: " + session.session_id + "\n"
            "Messages in session: " + str(session.message_count) + "\n"
            "Total sessions: " + str(stats["total_sessions"]) + "\n"
            "Platforms: " + platforms
        )
        return PlatformResponse(text=text)

    def _cmd_persona(self, msg: PlatformMessage, session: ConversationSession) -> PlatformResponse:
        idt = self.identity
        text = (
            "**Persona: " + idt.name + "**\n"
            "Tone: " + idt.tone + "\n"
            "Language: " + idt.language + "\n"
            "Traits: " + ", ".join(idt.traits) + "\n"
            "Rules: " + str(len(idt.rules))
        )
        return PlatformResponse(text=text)

    def _cleanup_loop(self) -> None:
        """Periodic cleanup of stale sessions."""
        while self._running:
            time.sleep(300)
            try:
                removed = self.conversations.cleanup_stale()
                if removed:
                    logger.info("Gateway: cleaned up %d stale sessions", removed)
            except Exception as e:
                logger.error("Gateway: cleanup error: %s", e)

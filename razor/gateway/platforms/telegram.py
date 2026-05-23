"""Telegram platform adapter — bidirectional conversation via Bot API."""
from __future__ import annotations

import json
import logging
import time
from typing import Any

import httpx

from razor.gateway.platforms.base import (
    BasePlatform,
    PlatformMessage,
    PlatformResponse,
)

logger = logging.getLogger(__name__)


class TelegramPlatform(BasePlatform):
    """Telegram Bot API adapter with polling-based message reception.

    Config:
        bot_token: Telegram Bot API token (required)
        allowed_users: list of user IDs allowed to interact (optional, empty = all)
        allowed_chats: list of chat IDs allowed for inbound/outbound messages (optional, empty = all)
        parse_mode: default parse mode for responses ("markdown", "html")
        poll_timeout: long-polling timeout in seconds
    """

    platform_name = "telegram"

    def __init__(self, config: dict[str, Any] | None = None):
        super().__init__(config)
        self._token: str = self.config.get("bot_token", "")
        self._base_url: str = f"https://api.telegram.org/bot{self._token}"
        self._offset: int = 0
        self._client: httpx.Client | None = None
        self._allowed_users: set[str] = set(self.config.get("allowed_users", []))
        self._allowed_chats: set[str] = set(self.config.get("allowed_chats", []))
        self._parse_mode: str = self.config.get("parse_mode", "markdown")
        self._poll_timeout: int = self.config.get("poll_timeout", 30)

    def connect(self) -> bool:
        """Connect to Telegram (verify bot token)."""
        if not self._token:
            logger.error("Telegram: no bot_token configured")
            return False

        try:
            self._client = httpx.Client(timeout=60.0)
            resp = self._client.get(f"{self._base_url}/getMe")
            data = resp.json()

            if data.get("ok"):
                bot_info = data.get("result", {})
                logger.info(
                    "Telegram: connected as @%s (id=%s)",
                    bot_info.get("username"),
                    bot_info.get("id"),
                )
                self._connected = True
                return True
            else:
                logger.error("Telegram: getMe failed: %s", data)
                return False

        except Exception as e:
            logger.error("Telegram: connect failed: %s", e)
            return False

    def disconnect(self) -> None:
        """Disconnect from Telegram."""
        if self._client:
            self._client.close()
            self._client = None
        self._connected = False
        logger.info("Telegram: disconnected")

    def poll(self, timeout: float = 30.0) -> list[PlatformMessage]:
        """Poll for new messages via getUpdates (long polling)."""
        if not self._client or not self._connected:
            return []

        try:
            resp = self._client.get(
                f"{self._base_url}/getUpdates",
                params={
                    "offset": self._offset,
                    "timeout": min(int(timeout), self._poll_timeout),
                    "allowed_updates": json.dumps(["message"]),
                },
            )
            data = resp.json()

            if not data.get("ok"):
                logger.warning("Telegram: getUpdates failed: %s", data.get("description"))
                return []

            messages = []
            for update in data.get("result", []):
                self._offset = max(self._offset, update["update_id"] + 1)

                raw_msg = update.get("message")
                if not raw_msg:
                    continue

                # Filter by allowed users/chats
                user_id = str(raw_msg.get("from", {}).get("id", ""))
                chat_id = str(raw_msg.get("chat", {}).get("id", ""))
                if self._allowed_users and user_id not in self._allowed_users:
                    continue
                if self._allowed_chats and chat_id not in self._allowed_chats:
                    continue

                msg = self._parse_message(raw_msg)
                if msg:
                    messages.append(msg)

            return messages

        except httpx.TimeoutException:
            return []
        except Exception as e:
            logger.error("Telegram: poll error: %s", e)
            return []

    def send(
        self,
        chat_id: str,
        response: PlatformResponse,
        thread_id: str | None = None,
    ) -> bool:
        """Send a message to a Telegram chat."""
        if not self._client:
            return False
        if self._allowed_chats and str(chat_id) not in self._allowed_chats:
            logger.warning("Telegram: blocked outbound send to non-allowed chat %s", chat_id)
            return False

        try:
            params: dict[str, Any] = {
                "chat_id": chat_id,
                "text": response.text[:4096],  # Telegram limit
            }

            # Thread support (forum topics)
            if thread_id:
                params["message_thread_id"] = int(thread_id)
            elif response.metadata.get("thread_id"):
                params["message_thread_id"] = int(response.metadata["thread_id"])

            parse_mode = response.parse_mode or self._parse_mode
            if parse_mode:
                params["parse_mode"] = parse_mode.capitalize()

            if response.reply_to:
                params["reply_to_message_id"] = int(response.reply_to)

            # Inline keyboard buttons
            if response.buttons:
                keyboard = []
                for row in response.buttons:
                    keyboard.append([
                        {"text": btn.get("text", ""), "callback_data": btn.get("callback_data", "")}
                        for btn in row
                    ])
                params["reply_markup"] = json.dumps({"inline_keyboard": keyboard})

            resp = self._client.post(f"{self._base_url}/sendMessage", data=params)
            result = resp.json()

            if not result.get("ok"):
                # Retry without parse_mode if formatting fails
                if parse_mode and "can't parse" in result.get("description", "").lower():
                    params.pop("parse_mode", None)
                    resp = self._client.post(f"{self._base_url}/sendMessage", data=params)
                    result = resp.json()

                if not result.get("ok"):
                    logger.warning("Telegram: sendMessage failed: %s", result.get("description"))
                    return False

            return True

        except Exception as e:
            logger.error("Telegram: send error: %s", e)
            return False

    def send_typing(self, chat_id: str) -> bool:
        """Send typing indicator."""
        if not self._client:
            return False
        try:
            self._client.post(
                f"{self._base_url}/sendChatAction",
                data={"chat_id": chat_id, "action": "typing"},
            )
            return True
        except Exception:
            return False

    def _parse_message(self, raw: dict[str, Any]) -> PlatformMessage | None:
        """Parse raw Telegram message into PlatformMessage."""
        text = raw.get("text", "")

        # Handle non-text messages
        if not text:
            # Check for voice, photo, document, etc.
            media = []
            if raw.get("voice"):
                media.append({"type": "voice", "file_id": raw["voice"]["file_id"]})
            elif raw.get("photo"):
                media.append({"type": "photo", "file_id": raw["photo"][-1]["file_id"]})
            elif raw.get("document"):
                media.append({"type": "document", "file_id": raw["document"]["file_id"]})

            if not media:
                return None
        else:
            media = []

        chat = raw.get("chat", {})
        user = raw.get("from", {})

        return PlatformMessage(
            platform="telegram",
            chat_id=str(chat.get("id", "")),
            thread_id=str(raw.get("message_thread_id")) if raw.get("message_thread_id") else None,
            user_id=str(user.get("id", "")),
            username=user.get("username", ""),
            text=text,
            message_id=str(raw.get("message_id", "")),
            reply_to=str(raw.get("reply_to_message", {}).get("message_id")) if raw.get("reply_to_message") else None,
            media=media,
            raw=raw,
            timestamp=raw.get("date", time.time()),
        )

    def status(self) -> dict[str, Any]:
        """Return Telegram platform status."""
        base = super().status()
        base.update({
            "bot_configured": bool(self._token),
            "allowed_users": len(self._allowed_users),
            "allowed_chats": len(self._allowed_chats),
            "poll_offset": self._offset,
        })
        return base

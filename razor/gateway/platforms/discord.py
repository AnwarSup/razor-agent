"""Discord platform adapter — bidirectional conversation via Discord Bot API."""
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


class DiscordPlatform(BasePlatform):
    """Discord Bot API adapter using HTTP (no WebSocket gateway).

    Config:
        bot_token: Discord bot token (required)
        application_id: Discord application ID (required for slash commands)
        allowed_guilds: list of guild IDs to restrict to (optional)
        api_version: Discord API version (default: "v10")
    """

    platform_name = "discord"
    API_BASE = "https://discord.com/api"

    def __init__(self, config: dict[str, Any] | None = None):
        super().__init__(config)
        self._token: str = self.config.get("bot_token", "")
        self._application_id: str = self.config.get("application_id", "")
        self._api_version: str = self.config.get("api_version", "v10")
        self._allowed_guilds: set[str] = set(self.config.get("allowed_guilds", []))
        self._client: httpx.Client | None = None
        self._last_message_id: str = "0"

    @property
    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bot {self._token}",
            "Content-Type": "application/json",
        }

    def connect(self) -> bool:
        """Connect to Discord (verify bot token)."""
        if not self._token:
            logger.error("Discord: no bot_token configured")
            return False

        try:
            self._client = httpx.Client(timeout=30.0, headers=self._headers)
            resp = self._client.get(f"{self.API_BASE}/{self._api_version}/users/@me")
            if resp.status_code == 200:
                data = resp.json()
                logger.info("Discord: connected as %s#%s (id=%s)", data.get("username"), data.get("discriminator"), data.get("id"))
                self._connected = True
                return True
            else:
                logger.error("Discord: auth failed: %s %s", resp.status_code, resp.text[:200])
                return False
        except Exception as e:
            logger.error("Discord: connect failed: %s", e)
            return False

    def disconnect(self) -> None:
        """Disconnect from Discord."""
        if self._client:
            self._client.close()
            self._client = None
        self._connected = False
        logger.info("Discord: disconnected")

    def poll(self, timeout: float = 30.0) -> list[PlatformMessage]:
        """Poll for new messages. Note: Discord uses WebSocket for real-time.

        This HTTP-based polling is a simplified fallback. For production,
        use discord.py with WebSocket gateway.
        """
        # Discord HTTP polling is limited — we check recent messages in DM channels
        # For production, recommend discord.py library with gateway WebSocket
        logger.debug("Discord: HTTP polling (simplified — use discord.py for production)")
        return []

    def send(
        self,
        chat_id: str,
        response: PlatformResponse,
        thread_id: str | None = None,
    ) -> bool:
        """Send a message to a Discord channel."""
        if not self._client:
            return False

        try:
            url = f"{self.API_BASE}/{self._api_version}/channels/{chat_id}/messages"
            payload: dict[str, Any] = {"content": response.text[:2000]}

            if response.reply_to:
                payload["message_reference"] = {"message_id": response.reply_to}

            if response.buttons:
                components = []
                for row in response.buttons:
                    action_row = {
                        "type": 1,
                        "components": [
                            {
                                "type": 2,
                                "style": 1,
                                "label": btn.get("text", ""),
                                "custom_id": btn.get("callback_data", btn.get("text", "")),
                            }
                            for btn in row
                        ],
                    }
                    components.append(action_row)
                payload["components"] = components

            resp = self._client.post(url, json=payload)
            if resp.status_code not in (200, 201):
                logger.warning("Discord: sendMessage failed: %s %s", resp.status_code, resp.text[:200])
                return False

            return True

        except Exception as e:
            logger.error("Discord: send error: %s", e)
            return False

    def _parse_message(self, raw: dict[str, Any]) -> PlatformMessage | None:
        """Parse raw Discord message into PlatformMessage."""
        author = raw.get("author", {})
        if author.get("bot"):
            return None  # Ignore bot messages

        return PlatformMessage(
            platform="discord",
            chat_id=str(raw.get("channel_id", "")),
            thread_id=str(raw.get("thread", {}).get("id")) if raw.get("thread") else None,
            user_id=str(author.get("id", "")),
            username=author.get("username", ""),
            text=raw.get("content", ""),
            message_id=str(raw.get("id", "")),
            reply_to=str(raw.get("message_reference", {}).get("message_id")) if raw.get("message_reference") else None,
            raw=raw,
            timestamp=time.time(),
        )

    def status(self) -> dict[str, Any]:
        """Return Discord platform status."""
        base = super().status()
        base.update({
            "bot_configured": bool(self._token),
            "application_id": self._application_id,
            "allowed_guilds": len(self._allowed_guilds),
        })
        return base

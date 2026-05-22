"""WeChat Work (WeCom / 企业微信) notification adapter.

Two modes:
1. Webhook mode (simplest) — just a robot webhook URL
2. API mode — uses CorpID + Secret + AgentID for app messages

Env vars:
    WECOM_WEBHOOK_URL  — Robot webhook URL (easiest, just paste the webhook key)
    WECOM_CORP_ID      — Corp ID (for API mode)
    WECOM_CORP_SECRET  — Corp secret (for API mode)
    WECOM_AGENT_ID     — Agent ID (for API mode)
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

import httpx

from razor.notifications.base import BaseNotificationAdapter, NotificationResult


class WeComAdapter(BaseNotificationAdapter):
    """Send text messages to WeChat Work (WeCom)."""

    platform = "wecom"

    # --- Webhook mode ---

    @classmethod
    def _webhook_url(cls) -> str | None:
        raw = os.getenv("WECOM_WEBHOOK_URL", "").strip()
        if raw:
            return raw if raw.startswith("https://") else f"https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key={raw}"
        return None

    @classmethod
    def _send_webhook(cls, message: str) -> NotificationResult:
        url = cls._webhook_url()
        if not url:
            return NotificationResult(
                success=False, platform=cls.platform,
                detail="WECOM_WEBHOOK_URL not configured",
            )

        payload = {"msgtype": "text", "text": {"content": message}}
        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(url, json=payload)
                data = resp.json()
        except Exception as exc:
            return NotificationResult(
                success=False, platform=cls.platform,
                detail=f"Webhook error: {exc}",
                raw={"exception": str(exc)},
            )

        if data.get("errcode") == 0:
            return NotificationResult(
                success=True, platform=cls.platform,
                detail="Sent via WeCom webhook",
                raw=data,
            )
        return NotificationResult(
            success=False, platform=cls.platform,
            detail=data.get("errmsg", "Unknown WeCom error"),
            raw=data,
        )

    # --- API mode ---

    @classmethod
    def _api_creds(cls) -> dict[str, str]:
        return {
            "corp_id": os.getenv("WECOM_CORP_ID", "").strip(),
            "corp_secret": os.getenv("WECOM_CORP_SECRET", "").strip(),
            "agent_id": os.getenv("WECOM_AGENT_ID", "").strip(),
        }

    @classmethod
    def _get_token(cls, corp_id: str, corp_secret: str) -> str | None:
        url = f"https://qyapi.weixin.qq.com/cgi-bin/gettoken?corpid={corp_id}&corpsecret={corp_secret}"
        try:
            with httpx.Client(timeout=10.0) as client:
                resp = client.get(url)
                data = resp.json()
                return data.get("access_token")
        except Exception:
            return None

    @classmethod
    def _send_api(cls, message: str, agent_id: str) -> NotificationResult:
        creds = cls._api_creds()
        token = cls._get_token(creds["corp_id"], creds["corp_secret"])
        if not token:
            return NotificationResult(
                success=False, platform=cls.platform,
                detail="Failed to get WeCom access token",
            )

        url = f"https://qyapi.weixin.qq.com/cgi-bin/message/send?access_token={token}"
        payload = {
            "touser": "@all",
            "msgtype": "text",
            "agentid": int(agent_id),
            "text": {"content": message},
            "safe": 0,
        }

        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.post(url, json=payload)
                data = resp.json()
        except Exception as exc:
            return NotificationResult(
                success=False, platform=cls.platform,
                detail=f"API error: {exc}",
                raw={"exception": str(exc)},
            )

        if data.get("errcode") == 0:
            return NotificationResult(
                success=True, platform=cls.platform,
                detail="Sent via WeCom API to @all",
                raw=data,
            )
        return NotificationResult(
            success=False, platform=cls.platform,
            detail=data.get("errmsg", "Unknown WeCom API error"),
            raw=data,
        )

    # --- Public interface ---

    @classmethod
    def send(
        cls,
        message: str,
        *,
        target: str | None = None,
        use_api: bool = False,
        **kwargs: Any,
    ) -> NotificationResult:
        if target:
            # If target looks like a webhook key, try webhook mode
            if target.startswith("https://") or len(target) < 50:
                os.environ["WECOM_WEBHOOK_URL"] = target
                return cls._send_webhook(message)

        if use_api or (not cls._webhook_url() and all(cls._api_creds().values())):
            creds = cls._api_creds()
            return cls._send_api(message, creds["agent_id"])

        return cls._send_webhook(message)

    @classmethod
    def check_config(cls) -> tuple[bool, str]:
        webhook = cls._webhook_url()
        creds = cls._api_creds()
        if webhook:
            return True, "WECOM_WEBHOOK_URL is set"
        if all(creds.values()):
            return True, "WeCom API credentials set (CorpID + Secret + AgentID)"
        return False, "Neither WECOM_WEBHOOK_URL nor WECOM_API_CREDS are set"

"""Pydantic schemas for Razor API."""

from __future__ import annotations

from typing import Any
from pydantic import BaseModel, Field


class TenantCreateRequest(BaseModel):
    name: str
    plan: str = "free"
    quota_tokens: int = 100000


class TenantCreateResponse(BaseModel):
    id: str
    name: str
    plan: str
    quota_tokens: int
    webhook_secret: str


class IssueKeyRequest(BaseModel):
    scopes: str = "read,execute"


class IssueKeyResponse(BaseModel):
    api_key: str
    prefix: str
    tenant_id: str
    scopes: str


class WebhookUpdateRequest(BaseModel):
    url: str


class BillingCheckoutRequest(BaseModel):
    amount_usd: float = Field(gt=0)


class GatewayRunRequest(BaseModel):
    user_input: str
    constraints: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class GuardDecisionResponse(BaseModel):
    tenant_id: str
    task_id: str
    decision: str
    status: str
    timestamp: str

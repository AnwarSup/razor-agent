# API

Razor Agent exposes two API surfaces:

## 1. Control Plane

Operator/admin endpoints for:

- tenant management
- key issuance
- webhook configuration
- billing stub control
- observability/admin surfaces

Auth model:

- `Authorization: Bearer <token>` when control token is configured

## 2. Tenant Gateway

Tenant execution endpoints for:

- submitting runs
- consuming runtime output
- tenant-scoped execution

Auth model:

- `X-Razor-Key: <tenant-api-key>`

## Current Direction

Recommended near-term endpoints:

- `POST /gateway/run`
- `POST /tenant`
- `POST /tenant/{id}/keys`
- `POST /tenant/{id}/webhook`
- `GET /tenant/{id}`
- `POST /billing/checkout/{id}`
- `POST /billing/stripe/webhook`

## Design Rules

- never leak tenant data across queries
- every trace should keep tenant metadata
- all side effects should be policy-bounded
- webhook payloads should be signed

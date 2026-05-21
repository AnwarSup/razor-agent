# Security Policy

Razor Agent is an execution runtime. Security boundaries are part of the product, not optional hardening.

## Supported Scope

This project is currently alpha. Report security issues involving:

- tenant isolation failure
- API key leakage
- control-plane auth bypass
- sandbox escape or policy bypass
- secret exposure in logs or traces
- provider key mishandling
- webhook signature weakness
- unbounded self-healing or retry loops

## Secret Handling

Never commit:

- `.env`
- API keys
- private keys
- wallet files
- cookies
- session tokens
- database dumps containing secrets

Use `.env.example` for placeholders only.

## Authentication Boundaries

- Control plane endpoints should use bearer token auth when configured.
- Tenant gateway endpoints should require tenant-scoped API key auth.
- Tenant data access must be scoped by tenant ID.

## Sandbox Boundaries

Sandbox execution must remain bounded by:

- timeout
- isolated working directory
- captured output
- policy checks before side effects

Current sandbox is not a complete zero-trust container boundary. Do not claim malicious-code-proof isolation unless a real container/gVisor/Firecracker runner is implemented.

## Webhook Security

Tenant webhooks should be signed with HMAC-SHA256 and include enough metadata for replay detection.

## Reporting

For now, open a private GitHub security advisory or contact the maintainers directly.

Include:

- affected version/commit
- reproduction steps
- impact
- proposed fix if known

## Maintainer Response

Expected triage priorities:

1. auth bypass / tenant leak
2. sandbox escape
3. secret exposure
4. unbounded spend / provider abuse
5. denial of service

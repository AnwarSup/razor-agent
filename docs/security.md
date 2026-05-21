# Security

See root `SECURITY.md` for reporting policy.

## Runtime Security Priorities

1. tenant isolation
2. auth boundaries
3. sandbox bounds
4. secret hygiene
5. cost abuse prevention

## Known Current Limits

Current sandbox is bounded but not full zero-trust isolation.

Missing claims we should NOT make yet:

- malicious-code-proof
- container-grade isolation
- network jail
- seccomp/gVisor/Firecracker level isolation

## Security Review Checklist

- [ ] control endpoints require bearer auth when configured
- [ ] tenant endpoints require tenant key auth
- [ ] traces persist `tenant_id`
- [ ] no secret values logged
- [ ] no silent provider escalation
- [ ] webhook signatures validated

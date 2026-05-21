# Claude / AI Coder Guide for Razor Agent

You are working inside Razor Agent, an enterprise-style AI execution runtime.

## Mission

Turn repeated AI work into cheaper, validated, reusable procedures.

## Work Style

- Be surgical.
- Read before changing.
- Do not rewrite unrelated modules.
- Preserve CLI mode.
- Preserve tenant-safe API behavior.
- Run tests before final answer.

## Do Not Break

- `razor run` / `razor plan` / `razor status`
- tenant API key auth via `X-Razor-Key`
- control-plane bearer auth when configured
- trace persistence
- sandbox timeout/bounds
- budget/cost ceiling behavior

## Preferred Changes

Good changes:

- add tests around existing behavior
- split fat modules without behavior drift
- add operator-visible status/timeline/proof data
- document config and examples
- make provider routing decisions explicit
- make cost savings visible

Bad changes:

- hidden global state
- unscoped tenant queries
- broad abstraction for one use case
- fake enterprise claims without evidence
- hardcoded tokens or provider keys

## Verification

Run:

```bash
python -m pytest tests -q
```

If changing CLI:

```bash
razor --help
razor status
```

If changing API:

```bash
python -m pytest tests/test_sandbox_api.py -q
```

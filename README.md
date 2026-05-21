# Razor Agent

**Provider-agnostic autonomous execution runtime with procedural memory and cost-aware routing.**

Razor Agent routes each task through the cheapest reliable execution path, then crystallizes repeated successful workflows into reusable procedural assets. Over time, repetitive tasks migrate from expensive LLM reasoning into deterministic, near-zero-cost execution.

## Why Razor Agent vs Hermes / OpenClaw

| Capability | Hermes | OpenClaw | **Razor Agent** |
|---|---|---|---|
| Procedural-first execution | ❌ | ❌ | **✅ Core design** |
| Skill crystallization | ❌ | ❌ | **✅ Auto-promote workflows** |
| Provider-agnostic | Partial | ❌ | **✅ Pluggable LLM/TTS/image/tool** |
| Budget-aware routing | ❌ | ❌ | **✅ Cost ceiling enforcement** |
| Policy-bounded autonomy | ❌ | ❌ | **✅ Governance guardrails** |
| Execution state machine | ❌ | ❌ | **✅ Full lifecycle tracking** |
| Invalidation model | ❌ | ❌ | **✅ Auto-disable stale skills** |

## Core Design

- **Procedural-first**: Reusable skills before expensive reasoning
- **Budget-aware**: Every route respects token and cost budgets
- **Policy-bounded**: All execution constrained by governance rules
- **Traceable**: Full audit trail per task, replayable
- **Provider-agnostic**: Pluggable LLM, TTS, image, embedding, and tool providers
- **Self-optimizing**: Successful workflows auto-crystallize into runtime assets

## Quick Start

```bash
# Install
pip install -e .

# Initialize config
razor init

# Run a task
razor run "deploy my app to staging"

# Preview plan without executing
razor plan "analyze this log file"

# Check system status
razor status

# List registered providers
razor providers

# List crystallized skills
razor skills
```

## Architecture

```
Ingress → Retrieval → Planning → Policy Gate → Execution → Verification → Memory → Crystallization
```

### Execution Modes

1. **Procedural**: Direct skill execution, zero LLM tokens
2. **Hybrid**: Lightweight reasoning + deterministic tool chain
3. **Agentic**: Full planning/tool-use loop with premium model

### Provider Registry

```python
from razor.providers.llm.mimo import MiMoProvider
from razor.providers.llm.openai import OpenAIProvider

engine.register_provider(MiMoProvider(api_key="...", is_free=True))
engine.register_provider(OpenAIProvider(api_key="...", model="gpt-4o"))
```

### Skill Crystallization

```python
from razor.memory.crystallizer import SkillCrystallizer
from razor.memory.procedural import SkillRegistry

crystallizer = SkillCrystallizer(SkillRegistry())
result = crystallizer.evaluate(trace)
# result: {"action": "created", "skill_id": "skill_00123"}
```

## Configuration

Default config at `~/.config/razor/config.yaml`:

```yaml
app_name: Razor Agent
debug: false
default_mode: hybrid
budget:
  token_ceiling: 100000
  cost_ceiling_usd: 5.0
  latency_ceiling_ms: 30000
  prefer_procedural: true
  max_retries: 3
policy:
  allow_network: true
  allow_side_effects: true
  require_approval_for: []
  blocked_domains: []
  max_spend_per_task_usd: 5.0
memory:
  db_path: ~/.config/razor/memory.db
  max_episodes: 10000
  skill_promotion_threshold: 3
  skill_stability_threshold: 0.85
providers:
  - name: mimo-free
    kind: llm
    is_free: true
    priority: 1
  - name: openai
    kind: llm
    priority: 2
  - name: anthropic
    kind: llm
    priority: 3
telemetry: true
log_level: INFO
```

## Project Structure

```
razor/
├── cli.py              # CLI entry point
├── config.py           # Settings management
├── runtime/
│   ├── engine.py       # Core execution engine
│   ├── planner.py      # Task planning & routing
│   ├── executor.py     # Procedural + agentic execution
│   ├── router.py       # Provider selection
│   └── state.py        # Execution state machine
├── providers/
│   ├── base.py         # Abstract provider interface
│   ├── registry.py     # Provider registry
│   └── llm/
│       ├── mimo.py     # MiMo provider
│       ├── openai.py   # OpenAI provider
│       └── ...         # Anthropic, Gemini, Local
├── memory/
│   ├── episodic.py     # Execution trace store
│   ├── semantic.py     # Stable knowledge store
│   ├── procedural.py   # Skill registry
│   └── crystallizer.py # Auto-promote workflows
├── policy/
│   ├── engine.py       # Policy evaluation
│   └── guardrails.py   # Safety checks
├── observability/
│   ├── tracer.py       # Trace store
│   └── telemetry.py    # Metrics collection
└── tools/
    ├── registry.py     # Tool registry
    └── dispatch.py     # Tool dispatcher
```

## License

MIT

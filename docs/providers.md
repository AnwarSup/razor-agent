# Providers

Razor Agent is provider agnostic.

## Provider Goals

- route to cheapest acceptable provider first
- escalate only when task complexity or policy requires it
- keep model/provider choice visible to operators

## Current Provider Families

- OpenAI-compatible
- Anthropic-compatible
- MiMo / free-model style providers
- local/offline providers

## Required Metadata Direction

Each provider should expose:

- provider name
- model name
- cost estimate
- latency estimate
- tool support
- availability / health

## Product Rule

Provider fallback must be explicit, inspectable, and recorded in trace metadata.

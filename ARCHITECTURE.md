# Razor Agent Architecture

## Overview

Provider-agnostic autonomous execution runtime that routes each task through the cheapest reliable path, then crystallizes repeated successful workflows into reusable procedural assets.

## Core Principles

1. Procedural execution beats generative execution.
2. Successful workflows become runtime assets.
3. All execution is policy-bounded.
4. Every run is inspectable and replayable.
5. Crystallization requires evidence.
6. Providers are pluggable.

## Architecture Layers

```
Ingress -> Planning -> Policy -> Execution -> Verification -> Memory -> Crystallization
```

## Provider Registry

All providers implement `BaseProvider`. Runtime selects provider based on task profile, budget, and availability.

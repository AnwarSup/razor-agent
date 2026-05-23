"""Task planning and routing decisions."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4
from dataclasses import asdict
from razor.runtime.compose import TaskDecomposer


@dataclass
class TaskEnvelope:
    """Canonical task object passed through the system."""

    user_input: str
    source: str = "manual"
    task_id: str = field(default_factory=lambda: str(uuid4()))
    trace_id: str = field(default_factory=lambda: str(uuid4()))
    submitted_at: str = field(default_factory=lambda: __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat())
    attachments: list[dict] = field(default_factory=list)
    context_refs: list[str] = field(default_factory=list)
    constraints: dict[str, Any] = field(default_factory=dict)
    budget: dict[str, Any] = field(default_factory=dict)
    risk_profile: str = "default"
    metadata: dict[str, Any] = field(default_factory=dict)
    session_id: str | None = None


@dataclass
class ExecutionPlan:
    """Planner output describing the chosen execution strategy."""

    mode: str  # procedural | hybrid | agentic
    selected_model: str = "free"
    plan_id: str = field(default_factory=lambda: str(uuid4()))
    selected_assets: list[str] = field(default_factory=list)
    needs_decomposition: bool = False
    subtasks: list[dict] = field(default_factory=list)
    tool_chain: list[str] = field(default_factory=list)
    policy_profile: str = "default"
    budget_profile: dict[str, Any] = field(default_factory=dict)
    verification_profile: str = "default"
    fallback_plan: dict[str, Any] | None = None
    reasoning_summary: str = ""
    estimated_cost_usd: float = 0.0
    estimated_tokens: int = 0


class ExecutionPlanner:
    """Plans execution strategy based on task complexity and available assets."""

    def __init__(self, memory_store=None, config=None):
        self.memory = memory_store
        self.config = config

    def plan(self, envelope: TaskEnvelope, retrieval_context: dict | None = None) -> ExecutionPlan:
        """Generate execution plan for a task."""
        # Sanitize and limit input
        raw_input = envelope.user_input
        if len(raw_input) > 10000:
            raw_input = raw_input[:10000] + "... [truncated]"
        envelope.user_input = raw_input.strip()

        retrieval_context = retrieval_context or {}

        # For short chat messages, avoid procedural skill auto-capture.
        # Telegram conversation traffic should go to the LLM route unless the user
        # explicitly invokes a command or a clearly matching workflow.
        skills = retrieval_context.get("procedural_candidates", [])
        file_skills = retrieval_context.get("file_skills", [])
        chat_sources = {"telegram", "discord", "chat", "gateway"}
        is_chat_traffic = envelope.source in chat_sources or str(envelope.metadata.get("platform", "")).lower() in chat_sources
        if is_chat_traffic and len(envelope.user_input.split()) < 5:
            skills = []
            file_skills = []

        # Check for exact procedural skill match
        if skills and skills[0].get("status", "active") == "active" and self._skill_confidence(skills[0]) > 0.9:
            skill_id = skills[0].get("id") or skills[0].get("skill_id")
            return ExecutionPlan(
                mode="procedural",
                selected_model="none",
                selected_assets=[skill_id],
                reasoning_summary=f"Direct procedural execution via skill {skill_id}",
                estimated_cost_usd=0.0,
                estimated_tokens=0,
            )

        # Check for hybrid (parameterized skill)
        if skills and self._skill_confidence(skills[0]) > 0.7:
            skill_id = skills[0].get("id") or skills[0].get("skill_id")
            return ExecutionPlan(
                mode="hybrid",
                selected_model="free",
                selected_assets=[skill_id],
                reasoning_summary=f"Hybrid execution with skill {skill_id} parameterization",
                estimated_cost_usd=0.01,
                estimated_tokens=500,
            )

        # Check for high-confidence file-based skills (Hermes-style SKILL.md)
        for fs in file_skills:
            if fs.get("score", 0.0) > 0.7:
                return ExecutionPlan(
                    mode="procedural",
                    selected_model="none",
                    selected_assets=[fs.get("name", "file-skill")],
                    reasoning_summary=f"File-based skill match: {fs.get('name', 'unknown')} (score={fs.get('score', 0.0):.2f})",
                    estimated_cost_usd=0.0,
                    estimated_tokens=0,
                )

        # Score complexity
        complexity = self._score_complexity(envelope)
        determinism = self._score_determinism(envelope, retrieval_context)

        if determinism > 0.7 and complexity < 0.4:
            result_plan = ExecutionPlan(
                mode="hybrid",
                selected_model="free",
                reasoning_summary="Low complexity, moderate determinism — hybrid with cheap model",
                estimated_cost_usd=0.05,
                estimated_tokens=2000,
            )
        elif complexity < 0.35:
            result_plan = ExecutionPlan(
                mode="hybrid",
                selected_model="free",
                reasoning_summary="Cheap-first path — task is small enough for compact free-model execution",
                estimated_cost_usd=0.02,
                estimated_tokens=800,
            )
        else:
            result_plan = ExecutionPlan(
                mode="agentic",
                selected_model="premium",
                reasoning_summary="High complexity or low determinism — full agentic execution",
                estimated_cost_usd=0.5,
                estimated_tokens=10000,
            )

        # --- Decomposition gate ---
        decomposer = TaskDecomposer()
        if decomposer.should_decompose(envelope.user_input):
            subtasks = decomposer.decompose(envelope.user_input)
            result_plan.needs_decomposition = True
            result_plan.subtasks = [asdict(st) for st in subtasks]
            result_plan.reasoning_summary += f" | decomposed into {len(subtasks)} subtasks"

        return result_plan

    def _skill_confidence(self, skill: dict) -> float:
        return skill.get("stability_score", 0.0)

    def _score_complexity(self, envelope: TaskEnvelope) -> float:
        """Score task complexity (0-1) using structural analysis."""
        import re

        text = envelope.user_input
        text_l = text.lower()
        score = 0.0

        # --- Length-weighted scoring ---
        words = text.split()
        score += min(len(words) / 100, 0.15)

        # Distinct concept density: unique meaningful words
        meaningful = [w for w in words if len(w) > 3]
        unique_ratio = len(set(w.lower() for w in meaningful)) / max(len(meaningful), 1)
        score += unique_ratio * 0.1

        # --- Multi-step detection ---
        # Numbered lists: 1. 2. 3. or 1) 2) 3)
        numbered_steps = len(re.findall(r'(?:^|\n)\s*\d+[\.\)]\s', text))
        if numbered_steps >= 3:
            score += 0.2
        elif numbered_steps >= 2:
            score += 0.1

        # Bullet points: - or * at line start
        bullet_steps = len(re.findall(r'(?:^|\n)\s*[\-\*]\s', text))
        if bullet_steps >= 3:
            score += 0.15
        elif bullet_steps >= 1:
            score += 0.08

        # Sequence markers
        seq_markers = sum(1 for w in ["then", "after that", "first", "next", "finally", "afterwards", "subsequently", "meanwhile"] if w in text_l)
        score += min(0.15, 0.05 * seq_markers)

        # --- Structural markers ---
        # Code blocks
        if "```" in text or re.search(r'(?:^|\n)    \S', text):
            score += 0.12

        # URLs
        url_count = len(re.findall(r'https?://\S+', text))
        if url_count > 0:
            score += min(0.1, 0.04 * url_count)

        # File paths
        file_path_count = len(re.findall(r'(?:/[\w\.\-]+){2,}|[\w\.\-]+\.(?:py|js|ts|yaml|yml|json|toml|cfg|conf|md|txt|rs|go|java|cpp|c|h)', text))
        if file_path_count > 0:
            score += min(0.1, 0.04 * file_path_count)

        # Addresses / config blocks (key=value patterns)
        config_patterns = len(re.findall(r'\w+=\S+', text))
        if config_patterns >= 3:
            score += 0.08

        # --- Request type classification ---
        # Questions suggest open-ended analysis (higher complexity)
        question_count = text.count("?")
        if question_count >= 2:
            score += 0.15
        elif question_count == 1:
            # Single question: check if it's an open-ended question
            if any(w in text_l for w in ["why", "how", "what", "explain", "compare", "analyze", "evaluate"]):
                score += 0.12
            else:
                score += 0.05

        # Analysis/exploration requests
        if any(w in text_l for w in ["analyze", "debug", "refactor", "design", "investigate", "evaluate", "compare", "review", "audit", "assess"]):
            score += 0.1

        # --- Domain complexity ---
        # Distributed systems
        dist_hits = sum(1 for w in ["distributed", "consensus", "raft", "paxos", "replication", "partition", "cap theorem", "microservice", "eventual consistency", "sharding"] if w in text_l)
        score += min(0.12, 0.06 * dist_hits)

        # ML / AI
        ml_hits = sum(1 for w in ["neural", "training", "model", "gradient", "backpropagation", "embedding", "transformer", "reinforcement", "inference", "fine-tune", "machine learning", "deep learning"] if w in text_l)
        score += min(0.1, 0.05 * ml_hits)

        # Security
        sec_hits = sum(1 for w in ["security", "vulnerability", "exploit", "authentication", "authorization", "encryption", "certificate", "oauth", "jwt", "injection", "xss", "csrf"] if w in text_l)
        score += min(0.1, 0.05 * sec_hits)

        # Architecture / system design
        arch_hits = sum(1 for w in ["architecture", "system design", "scalability", "throughput", "latency", "bottleneck", "trade-off", "tradeoff", "infrastructure", "orchestration"] if w in text_l)
        score += min(0.1, 0.05 * arch_hits)

        # Original keyword hits (kept for backward compat)
        keyword_hits = sum(1 for w in ["analyze", "debug", "refactor", "design", "system", "algorithm"] if w in text_l)
        score += min(0.15, 0.05 * keyword_hits)

        # --- Attachment/context bonus (preserved) ---
        score += 0.15 if envelope.attachments else 0
        score += 0.15 if envelope.context_refs else 0

        return min(score, 1.0)

    def _score_determinism(self, envelope: TaskEnvelope, context: dict) -> float:
        """Score how deterministic the task is (0-1) using structural analysis."""
        import re

        score = 0.0
        text = envelope.user_input
        text_l = text.lower()

        # --- Similar runs influence (progressive weighting) ---
        similar_count = context.get("similar_runs_count", 0)
        if similar_count >= 3:
            score += 0.5
        elif similar_count == 2:
            score += 0.3
        elif similar_count == 1:
            score += 0.2
        # 0 runs adds nothing

        # --- Procedural candidates ---
        if context.get("procedural_candidates"):
            score += 0.2

        # --- Imperative verb detection (expanded) ---
        high_determinism_verbs = ["deploy", "build", "run", "test", "lint", "format", "compile", "install", "migrate", "push", "pull", "merge", "rebase", "release", "publish"]
        med_determinism_verbs = ["create", "write", "generate", "fix", "patch", "update", "configure", "setup", "set up", "init", "initialize", "scaffold", "rename", "move", "copy", "delete", "remove", "clean"]
        low_determinism_verbs = ["debug", "investigate", "explore", "think", "consider", "evaluate"]

        high_hits = sum(1 for w in high_determinism_verbs if w in text_l)
        med_hits = sum(1 for w in med_determinism_verbs if w in text_l)
        low_hits = sum(1 for w in low_determinism_verbs if w in text_l)

        score += min(0.25, 0.12 * high_hits)
        score += min(0.2, 0.08 * med_hits)
        # Low-determinism verbs actually reduce score
        score -= min(0.15, 0.08 * low_hits)

        # --- Pattern matching: repetitive/procedural patterns ---
        # Repeated sentence structures (e.g., "do X. do Y. do Z.")
        sentences = re.split(r'[.!?]\s+', text)
        if len(sentences) >= 3:
            # Check if sentences start with similar patterns
            starters = [s.strip().split()[0].lower() for s in sentences if s.strip().split()]
            if len(starters) >= 3:
                most_common_count = max(starters.count(w) for w in set(starters))
                if most_common_count >= 3:
                    score += 0.1

        # --- File/URL pattern detection ---
        file_paths = re.findall(r'(?:/[\w\.\-]+){2,}|[\w\.\-]+\.(?:py|js|ts|yaml|yml|json|toml|cfg|conf|md|txt|rs|go|java|cpp|c|h|sh|bash)', text)
        if file_paths:
            score += min(0.15, 0.05 * len(file_paths))

        urls = re.findall(r'https?://\S+', text)
        if urls:
            score += min(0.1, 0.04 * len(urls))

        # --- Command-like patterns ---
        # Shell commands, code snippets
        if re.search(r'(?:^|\n)\s*(?:\$|>|#)\s*\w', text):
            score += 0.1
        if "```" in text:
            score += 0.05

        return min(max(score, 0.0), 1.0)

"""System prompt builder — generates LLM system prompts from identity + context."""
from __future__ import annotations

from typing import Any

from razor.persona.identity import Identity


class SystemPromptBuilder:
    """Builds system prompts for gateway conversations.

    Combines:
    - Identity (who the agent is)
    - Available tools (what it can do)
    - Conversation context (session history, user info)
    - Runtime state (budget, active skills, provider)
    """

    def __init__(self, identity: Identity | None = None):
        self.identity = identity or Identity()

    def build(
        self,
        *,
        tools: list[dict[str, Any]] | None = None,
        skills: list[dict[str, Any]] | None = None,
        user_context: str | None = None,
        runtime_context: str | None = None,
        extra_instructions: str | None = None,
    ) -> str:
        """Build a complete system prompt.

        Args:
            tools: Available tool descriptions [{name, description, schema}]
            skills: Active skill descriptions [{name, description, triggers}]
            user_context: User-specific context (name, preferences, history)
            runtime_context: Runtime state (budget, provider, mode)
            extra_instructions: Additional instructions to append

        Returns:
            Complete system prompt string
        """
        sections = []

        # Section 1: Identity
        sections.append(self._build_identity_section())

        # Section 2: Behavioral rules
        sections.append(self._build_rules_section())

        # Section 3: Tools
        if tools:
            sections.append(self._build_tools_section(tools))

        # Section 4: Skills
        if skills:
            sections.append(self._build_skills_section(skills))

        # Section 5: User context
        if user_context:
            sections.append("## User Context\n" + user_context)

        # Section 6: Runtime context
        if runtime_context:
            sections.append("## Runtime State\n" + runtime_context)

        # Section 7: Extra instructions
        if extra_instructions:
            sections.append("## Additional Instructions\n" + extra_instructions)

        return "\n\n".join(sections)

    def _build_identity_section(self) -> str:
        idt = self.identity
        traits_str = ", ".join(idt.traits)
        topics_str = ", ".join(idt.support_topics)

        return (
            "# " + idt.name + " — " + idt.tagline + "\n\n"
            + "Version: " + idt.version + "\n"
            + "Tone: " + idt.tone + " | Language: " + idt.language + " | Formality: " + idt.formality + "\n"
            + "Traits: " + traits_str + "\n"
            + "Expertise: " + topics_str
        )

    def _build_rules_section(self) -> str:
        rules = self.identity.rules
        if not rules:
            return ""
        lines = ["## Behavioral Rules"] + ["- " + r for r in rules]
        return "\n".join(lines)

    def _build_tools_section(self, tools: list[dict[str, Any]]) -> str:
        lines = ["## Available Tools"]
        for t in tools:
            name = t.get("name", "unknown")
            desc = t.get("description", "no description")
            lines.append("- **" + name + "**: " + desc)
        return "\n".join(lines)

    def _build_skills_section(self, skills: list[dict[str, Any]]) -> str:
        lines = ["## Active Skills"]
        for s in skills:
            name = s.get("name", "unknown")
            desc = s.get("description", "no description")
            triggers = s.get("triggers", [])
            trigger_str = ", ".join(triggers) if triggers else "manual"
            lines.append("- **" + name + "** (" + trigger_str + "): " + desc)
        return "\n".join(lines)

    def build_short(self) -> str:
        """Build a short identity-only prompt (for quick responses)."""
        idt = self.identity
        first_rule = idt.rules[0] if idt.rules else ""
        return "You are " + idt.name + " — " + idt.tagline + ". Tone: " + idt.tone + ". " + first_rule

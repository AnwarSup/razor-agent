"""Razor Agent Persona System — identity, prompt building, personality."""
from razor.persona.identity import Identity, default_identity
from razor.persona.prompt import SystemPromptBuilder
from razor.persona.loader import load_persona, save_persona

__all__ = ["Identity", "SystemPromptBuilder", "default_identity", "load_persona", "save_persona"]

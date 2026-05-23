"""Tests for Razor persona system — identity, prompt builder, loader."""
import json
import pytest
from pathlib import Path

from razor.persona.identity import Identity, default_identity
from razor.persona.prompt import SystemPromptBuilder
from razor.persona.loader import load_persona, save_persona


class TestIdentity:
    def test_default_identity(self):
        idt = default_identity()
        assert idt.name == "Razor"
        assert idt.tone == "direct"
        assert idt.language == "en"
        assert len(idt.traits) > 0
        assert len(idt.rules) > 0
        assert len(idt.support_topics) > 0

    def test_identity_from_dict(self):
        data = {
            "name": "TestBot",
            "tone": "friendly",
            "language": "id",
            "traits": ["smart", "fast"],
            "rules": ["Be helpful"],
        }
        idt = Identity.from_dict(data)
        assert idt.name == "TestBot"
        assert idt.tone == "friendly"
        assert idt.language == "id"
        assert idt.traits == ["smart", "fast"]
        assert idt.rules == ["Be helpful"]

    def test_identity_from_dict_ignores_unknown_fields(self):
        data = {"name": "Test", "unknown_field": "value", "another": 123}
        idt = Identity.from_dict(data)
        assert idt.name == "Test"
        assert not hasattr(idt, "unknown_field")

    def test_identity_describe(self):
        idt = Identity(name="X", tone="casual")
        d = idt.describe()
        assert d["name"] == "X"
        assert d["tone"] == "casual"
        assert "traits" in d
        assert "rules" in d

    def test_identity_roundtrip(self):
        original = default_identity()
        data = original.describe()
        restored = Identity.from_dict(data)
        assert restored.name == original.name
        assert restored.tone == original.tone
        assert restored.traits == original.traits

    def test_identity_custom_metadata(self):
        idt = Identity(metadata={"custom_key": "custom_value"})
        assert idt.metadata["custom_key"] == "custom_value"
        d = idt.describe()
        assert d["metadata"]["custom_key"] == "custom_value"


class TestSystemPromptBuilder:
    def test_build_basic(self):
        builder = SystemPromptBuilder()
        prompt = builder.build()
        assert "Razor" in prompt
        assert "Behavioral Rules" in prompt

    def test_build_with_tools(self):
        builder = SystemPromptBuilder()
        tools = [
            {"name": "search", "description": "Web search"},
            {"name": "execute", "description": "Run code"},
        ]
        prompt = builder.build(tools=tools)
        assert "Available Tools" in prompt
        assert "search" in prompt
        assert "execute" in prompt

    def test_build_with_skills(self):
        builder = SystemPromptBuilder()
        skills = [
            {"name": "debug", "description": "Debug code", "triggers": ["error", "bug"]},
        ]
        prompt = builder.build(skills=skills)
        assert "Active Skills" in prompt
        assert "debug" in prompt
        assert "error, bug" in prompt

    def test_build_with_context(self):
        builder = SystemPromptBuilder()
        prompt = builder.build(
            user_context="User: John, prefers Python",
            runtime_context="Budget: $1.00, Provider: openai",
        )
        assert "User Context" in prompt
        assert "John" in prompt
        assert "Runtime State" in prompt
        assert "Budget" in prompt

    def test_build_short(self):
        builder = SystemPromptBuilder()
        short = builder.build_short()
        assert "Razor" in short
        assert len(short) < 200

    def test_build_with_custom_identity(self):
        idt = Identity(name="Atlas", tone="professional", traits=["precise"])
        builder = SystemPromptBuilder(idt)
        prompt = builder.build()
        assert "Atlas" in prompt
        assert "professional" in prompt
        assert "precise" in prompt

    def test_build_no_rules(self):
        idt = Identity(rules=[])
        builder = SystemPromptBuilder(idt)
        prompt = builder.build()
        assert "Behavioral Rules" not in prompt


class TestPersonaLoader:
    def test_save_and_load_json(self, tmp_path):
        original = Identity(name="TestBot", tone="casual", language="id")
        save_persona(original, tmp_path / "persona.json")

        loaded = load_persona(tmp_path / "persona.json")
        assert loaded.name == "TestBot"
        assert loaded.tone == "casual"
        assert loaded.language == "id"

    def test_load_directory(self, tmp_path):
        idt = Identity(name="DirBot")
        save_persona(idt, tmp_path)
        loaded = load_persona(tmp_path)
        assert loaded.name == "DirBot"

    def test_load_missing_file_returns_default(self):
        loaded = load_persona("/nonexistent/path/persona.json")
        assert loaded.name == "Razor"

    def test_load_empty_directory_returns_default(self, tmp_path):
        loaded = load_persona(tmp_path)
        assert loaded.name == "Razor"

    def test_load_invalid_json_returns_default(self, tmp_path):
        bad_file = tmp_path / "persona.json"
        bad_file.write_text("not valid json {{{")
        loaded = load_persona(bad_file)
        assert loaded.name == "Razor"

    def test_save_creates_parent_dirs(self, tmp_path):
        nested = tmp_path / "a" / "b" / "c" / "persona.json"
        save_persona(Identity(name="Nested"), nested)
        assert nested.exists()
        loaded = load_persona(nested)
        assert loaded.name == "Nested"

    def test_save_to_directory(self, tmp_path):
        save_persona(Identity(name="DirSave"), tmp_path)
        persona_file = tmp_path / "persona.json"
        assert persona_file.exists()
        data = json.loads(persona_file.read_text())
        assert data["name"] == "DirSave"

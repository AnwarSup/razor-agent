"""Tests for session management, search, and engine integration."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from razor.runtime.planner import TaskEnvelope
from razor.session import SessionManager, SessionSearch
from razor.session.manager import Session, Turn
from razor.session.search import SearchResult


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def db_path(tmp_path: Path) -> str:
    """Return a path to a temporary database file."""
    return str(tmp_path / "test_sessions.db")


@pytest.fixture()
def manager(db_path: str) -> SessionManager:
    """Create a SessionManager pointing at the temporary DB."""
    return SessionManager(db_path=db_path, tenant_id="test-tenant")


@pytest.fixture()
def search(manager: SessionManager) -> SessionSearch:
    """Create a SessionSearch backed by the test manager."""
    return SessionSearch(manager)


# ---------------------------------------------------------------------------
# Session CRUD tests
# ---------------------------------------------------------------------------


def test_create_session(manager: SessionManager) -> None:
    """Creating a session yields a Session with correct fields."""
    session = manager.create_session(title="Hello World")
    assert isinstance(session, Session)
    assert session.session_id
    assert session.tenant_id == "test-tenant"
    assert session.title == "Hello World"
    assert session.message_count == 0
    assert session.status == "active"


def test_get_session(manager: SessionManager) -> None:
    """get_session retrieves the same session by ID."""
    s = manager.create_session(title="lookup")
    fetched = manager.get_session(s.session_id)
    assert fetched is not None
    assert fetched.session_id == s.session_id
    assert fetched.title == "lookup"


def test_list_sessions(manager: SessionManager) -> None:
    """list_sessions returns sessions ordered by last_activity DESC."""
    s1 = manager.create_session(title="first")
    time.sleep(0.05)
    s2 = manager.create_session(title="second")
    sessions = manager.list_sessions()
    ids = [s.session_id for s in sessions]
    assert s2.session_id in ids
    assert s1.session_id in ids
    # second should appear before first (most recent first)
    assert ids.index(s2.session_id) < ids.index(s1.session_id)


# ---------------------------------------------------------------------------
# Turn tests
# ---------------------------------------------------------------------------


def test_add_turn_updates_session(manager: SessionManager) -> None:
    """add_turn increments message_count and updates last_activity."""
    s = manager.create_session()
    t = manager.add_turn(s.session_id, role="user", content="hi")
    assert isinstance(t, Turn)
    assert t.role == "user"
    assert t.content == "hi"
    refreshed = manager.get_session(s.session_id)
    assert refreshed is not None
    assert refreshed.message_count == 1
    assert refreshed.last_activity >= s.created_at


def test_get_turns_ordered(manager: SessionManager) -> None:
    """get_turns returns turns in chronological order."""
    s = manager.create_session()
    for i in range(5):
        manager.add_turn(s.session_id, role="user", content=f"msg-{i}")
    turns = manager.get_turns(s.session_id)
    assert len(turns) == 5
    contents = [t.content for t in turns]
    assert contents == [f"msg-{i}" for i in range(5)]


def test_recent_turns_reversed(manager: SessionManager) -> None:
    """recent_turns returns the last N turns in chronological order."""
    s = manager.create_session()
    for i in range(10):
        manager.add_turn(s.session_id, role="user", content=f"turn-{i}")
    recent = manager.recent_turns(s.session_id, n=3)
    assert len(recent) == 3
    # Should be chronological (oldest of the 3 first)
    assert recent[0].content == "turn-7"
    assert recent[2].content == "turn-9"


# ---------------------------------------------------------------------------
# Archive / Delete
# ---------------------------------------------------------------------------


def test_archive_session(manager: SessionManager) -> None:
    """archive_session changes status to 'archived'."""
    s = manager.create_session()
    manager.archive_session(s.session_id)
    archived = manager.get_session(s.session_id)
    assert archived is not None
    assert archived.status == "archived"
    # Should not appear in active list
    active = manager.list_sessions(status="active")
    assert all(x.session_id != s.session_id for x in active)


def test_delete_cascades_turns(manager: SessionManager) -> None:
    """delete_session removes the session and all its turns."""
    s = manager.create_session()
    manager.add_turn(s.session_id, role="user", content="a")
    manager.add_turn(s.session_id, role="assistant", content="b")
    manager.delete_session(s.session_id)
    assert manager.get_session(s.session_id) is None
    assert manager.get_turns(s.session_id) == []


# ---------------------------------------------------------------------------
# Tenant isolation
# ---------------------------------------------------------------------------


def test_tenant_isolation(db_path: Path) -> None:
    """Sessions in different tenants are invisible to each other."""
    mgr_a = SessionManager(db_path=db_path, tenant_id="tenant-a")
    mgr_b = SessionManager(db_path=db_path, tenant_id="tenant-b")
    s_a = mgr_a.create_session(title="A's session")
    mgr_a.add_turn(s_a.session_id, role="user", content="secret-a")

    # tenant-b cannot see tenant-a's sessions
    assert mgr_b.list_sessions() == []
    assert mgr_b.get_session(s_a.session_id) is None
    assert mgr_b.get_turns(s_a.session_id) == []


# ---------------------------------------------------------------------------
# FTS5 search
# ---------------------------------------------------------------------------


def test_fts5_search_basic(search: SessionSearch, manager: SessionManager) -> None:
    """search returns results matching the query text."""
    s = manager.create_session(title="Python session")
    manager.add_turn(s.session_id, role="user", content="How do I use Python decorator syntax?")
    manager.add_turn(s.session_id, role="assistant", content="A decorator wraps functions.")
    # Allow FTS5 indexing
    time.sleep(0.05)
    results = search.search("decorator syntax", limit=5)
    assert len(results) >= 1
    assert any("decorator" in r.content_snippet.lower() for r in results)


def test_fts5_search_returns_snippet(
    search: SessionSearch, manager: SessionManager
) -> None:
    """search results include a non-empty snippet."""
    s = manager.create_session()
    manager.add_turn(
        s.session_id,
        role="user",
        content="The quick brown fox jumps over the lazy dog in the forest",
    )
    time.sleep(0.05)
    results = search.search("forest", limit=1)
    assert len(results) == 1
    assert results[0].content_snippet  # non-empty
    assert isinstance(results[0], SearchResult)


def test_search_in_specific_session(
    search: SessionSearch, manager: SessionManager
) -> None:
    """search_in_session only returns turns from that session."""
    s1 = manager.create_session(title="Session 1")
    s2 = manager.create_session(title="Session 2")
    manager.add_turn(s1.session_id, role="user", content="apple pie recipe")
    manager.add_turn(s2.session_id, role="user", content="banana bread recipe")
    time.sleep(0.05)
    hits = search.search_in_session(s1.session_id, "apple")
    assert len(hits) >= 1
    assert all(h.session_id == s1.session_id for h in hits)


# ---------------------------------------------------------------------------
# Engine session integration
# ---------------------------------------------------------------------------


def test_engine_logs_turns_when_session_id(tmp_path: Path) -> None:
    """When session_id is set on the envelope, engine run() logs turns."""
    from razor.runtime.engine import ExecutionEngine

    db_path = str(tmp_path / "engine_test.db")
    engine = ExecutionEngine()
    # Override the session_manager with our temp DB
    engine.session_manager = SessionManager(db_path=db_path, tenant_id="engine-test")
    session = engine.session_manager.create_session(title="Engine test")

    envelope = TaskEnvelope(
        user_input="Hello from session test",
        session_id=session.session_id,
        metadata={"tenant_id": "engine-test"},
    )
    engine.run(envelope)

    # Verify turns were logged
    turns = engine.session_manager.get_turns(session.session_id)
    roles = [t.role for t in turns]
    assert "user" in roles, "user turn should be logged"
    assert "assistant" in roles, "assistant turn should be logged"
    user_turn = next(t for t in turns if t.role == "user")
    assert user_turn.content == "Hello from session test"
    assistant_turn = next(t for t in turns if t.role == "assistant")
    assert assistant_turn.content  # should have summary content


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


def test_get_session_returns_none_for_missing(manager: SessionManager) -> None:
    """get_session returns None for a nonexistent ID."""
    assert manager.get_session("nonexistent-id") is None


def test_for_tenant_fluent(manager: SessionManager) -> None:
    """for_tenant returns a new manager scoped to a different tenant."""
    other = manager.for_tenant("other-tenant")
    assert other.tenant_id == "other-tenant"
    s = other.create_session(title="Other tenant session")
    assert s.tenant_id == "other-tenant"
    # Original manager should not see it
    assert manager.get_session(s.session_id) is None


def test_add_turn_tokens_and_cost(manager: SessionManager) -> None:
    """add_turn records token usage and cost."""
    s = manager.create_session()
    t = manager.add_turn(
        s.session_id,
        role="assistant",
        content="Response",
        tokens_used=150,
        cost_usd=0.002,
    )
    assert t.tokens_used == 150
    assert t.cost_usd == 0.002

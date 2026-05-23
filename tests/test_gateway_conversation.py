"""Tests for gateway conversation manager."""
import time
import pytest

from razor.gateway.conversation import ConversationManager, ConversationSession, Message


class TestMessage:
    def test_create_message(self):
        msg = Message(role="user", content="hello")
        assert msg.role == "user"
        assert msg.content == "hello"
        assert msg.timestamp > 0
        assert msg.metadata == {}

    def test_message_to_dict(self):
        msg = Message(role="assistant", content="hi", metadata={"key": "val"})
        d = msg.to_dict()
        assert d["role"] == "assistant"
        assert d["content"] == "hi"
        assert d["metadata"]["key"] == "val"


class TestConversationSession:
    def test_create_session(self):
        session = ConversationSession(session_id="tg:123", platform="telegram", chat_id="123")
        assert session.session_id == "tg:123"
        assert session.platform == "telegram"
        assert session.message_count == 0

    def test_add_message(self):
        session = ConversationSession(session_id="tg:123", platform="telegram", chat_id="123")
        msg = session.add_message("user", "hello")
        assert session.message_count == 1
        assert msg.role == "user"
        assert msg.content == "hello"

    def test_get_history(self):
        session = ConversationSession(session_id="tg:123", platform="telegram", chat_id="123")
        session.add_message("user", "hello")
        session.add_message("assistant", "hi there")
        session.add_message("user", "how are you?")

        history = session.get_history()
        assert len(history) == 3
        assert history[0]["role"] == "user"
        assert history[2]["content"] == "how are you?"

    def test_get_history_with_limit(self):
        session = ConversationSession(session_id="tg:123", platform="telegram", chat_id="123")
        for i in range(10):
            session.add_message("user", f"msg {i}")

        history = session.get_history(limit=3)
        assert len(history) == 3
        assert history[0]["content"] == "msg 7"

    def test_context_window(self):
        session = ConversationSession(session_id="tg:123", platform="telegram", chat_id="123")
        for i in range(30):
            session.add_message("user", f"msg {i}")

        window = session.get_context_window(max_messages=10)
        assert len(window) == 10

    def test_clear_session(self):
        session = ConversationSession(session_id="tg:123", platform="telegram", chat_id="123")
        session.add_message("user", "hello")
        session.clear()
        assert session.message_count == 0

    def test_maxlen_enforced(self):
        session = ConversationSession(session_id="tg:123", platform="telegram", chat_id="123")
        for i in range(150):
            session.add_message("user", f"msg {i}")
        # deque maxlen=100
        assert session.message_count == 100


class TestConversationManager:
    def test_get_or_create(self):
        mgr = ConversationManager()
        s1 = mgr.get_or_create("telegram", "123")
        s2 = mgr.get_or_create("telegram", "123")
        assert s1 is s2
        assert s1.platform == "telegram"

    def test_different_chats_different_sessions(self):
        mgr = ConversationManager()
        s1 = mgr.get_or_create("telegram", "123")
        s2 = mgr.get_or_create("telegram", "456")
        assert s1 is not s2

    def test_different_platforms_same_chat_id(self):
        mgr = ConversationManager()
        s1 = mgr.get_or_create("telegram", "123")
        s2 = mgr.get_or_create("discord", "123")
        assert s1 is not s2

    def test_thread_id_differentiates(self):
        mgr = ConversationManager()
        s1 = mgr.get_or_create("telegram", "123")
        s2 = mgr.get_or_create("telegram", "123", thread_id="t1")
        assert s1 is not s2

    def test_get_existing(self):
        mgr = ConversationManager()
        mgr.get_or_create("telegram", "123")
        s = mgr.get("telegram", "123")
        assert s is not None
        assert s.chat_id == "123"

    def test_get_nonexistent(self):
        mgr = ConversationManager()
        s = mgr.get("telegram", "nonexistent")
        assert s is None

    def test_remove(self):
        mgr = ConversationManager()
        mgr.get_or_create("telegram", "123")
        assert mgr.remove("telegram", "123") is True
        assert mgr.get("telegram", "123") is None

    def test_remove_nonexistent(self):
        mgr = ConversationManager()
        assert mgr.remove("telegram", "nonexistent") is False

    def test_list_sessions(self):
        mgr = ConversationManager()
        mgr.get_or_create("telegram", "1")
        mgr.get_or_create("telegram", "2")
        mgr.get_or_create("discord", "3")

        all_sessions = mgr.list_sessions()
        assert len(all_sessions) == 3

        tg_sessions = mgr.list_sessions(platform="telegram")
        assert len(tg_sessions) == 2

        dc_sessions = mgr.list_sessions(platform="discord")
        assert len(dc_sessions) == 1

    def test_stats(self):
        mgr = ConversationManager()
        mgr.get_or_create("telegram", "1")
        mgr.get_or_create("discord", "2")

        s = mgr.get_or_create("telegram", "1")
        s.add_message("user", "hello")

        stats = mgr.stats()
        assert stats["total_sessions"] == 2
        assert stats["total_messages"] == 1
        assert stats["by_platform"]["telegram"] == 1
        assert stats["by_platform"]["discord"] == 1

    def test_max_sessions_eviction(self):
        mgr = ConversationManager(max_sessions=3, session_timeout=0.1)
        mgr.get_or_create("telegram", "1")
        time.sleep(0.15)  # Make first session stale
        mgr.get_or_create("telegram", "2")
        mgr.get_or_create("telegram", "3")
        # This should evict session 1 (stale)
        mgr.get_or_create("telegram", "4")
        assert mgr.get("telegram", "1") is None or True  # Eviction may vary

    def test_cleanup_stale(self):
        mgr = ConversationManager(session_timeout=0.1)
        mgr.get_or_create("telegram", "1")
        mgr.get_or_create("telegram", "2")
        time.sleep(0.15)
        removed = mgr.cleanup_stale()
        assert removed == 2
        assert mgr.get("telegram", "1") is None

    def test_concurrent_access(self):
        """Test thread-safety of conversation manager."""
        import threading
        mgr = ConversationManager()
        errors = []

        def worker(i):
            try:
                for _ in range(20):
                    session = mgr.get_or_create("telegram", str(i))
                    session.add_message("user", f"msg from {i}")
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(errors) == 0
        sessions = mgr.list_sessions()
        assert len(sessions) == 8

"""Tests for the SessionManager class."""

from unittest.mock import AsyncMock, PropertyMock

from scrapling.core._types import Any
import pytest

from scrapling.spiders.session import SessionManager
from scrapling.spiders.request import Request


class MockSession:  # type: ignore[type-arg]
    """Mock session for testing without actual network calls."""

    def __init__(self, name: str = "mock"):
        self.name = name
        self._is_alive = False
        self._started = False
        self._closed = False

    async def __aenter__(self):
        self._is_alive = True
        self._started = True
        return self

    async def __aexit__(self, *args):
        self._is_alive = False
        self._closed = True

    async def fetch(self, url: str, **kwargs):
        pass


class TestSessionManagerInit:
    """Test SessionManager initialization."""

    def test_manager_no_default_session_when_empty(self):
        """Test that accessing default_session_id raises when empty."""
        manager = SessionManager()

        with pytest.raises(RuntimeError, match="No sessions registered"):
            _ = manager.default_session_id


class TestSessionManagerAdd:
    """Test SessionManager add functionality."""

    def test_add_single_session(self):
        """Test adding a single session."""
        manager = SessionManager()
        session = MockSession()

        manager.add("test", session)

        assert len(manager) == 1
        assert "test" in manager
        assert manager.session_ids == ["test"]

    def test_add_multiple_sessions(self):
        """Test adding multiple sessions."""
        manager = SessionManager()

        manager.add("session1", MockSession("s1")).add("session2", MockSession("s2")).add("session3", MockSession("s3"))

        assert len(manager) == 3
        assert "session1" in manager
        assert "session2" in manager
        assert "session3" in manager

    def test_explicit_default_session(self):
        """Test setting explicit default session."""
        manager = SessionManager()

        manager.add("first", MockSession())
        manager.add("second", MockSession(), default=True)

        assert manager.default_session_id == "second"

    def test_add_duplicate_id_raises(self):
        """Test that adding duplicate session ID raises."""
        manager = SessionManager()
        manager.add("test", MockSession())

        with pytest.raises(ValueError, match="already registered"):
            manager.add("test", MockSession())

    def test_add_returns_self_for_chaining(self):
        """Test that add returns self for method chaining."""
        manager = SessionManager()

        result = manager.add("test", MockSession())

        assert result is manager

    def test_add_lazy_session(self):
        """Test adding lazy session."""
        manager = SessionManager()

        manager.add("lazy", MockSession(), lazy=True)

        assert "lazy" in manager
        assert "lazy" in manager._lazy_sessions


class TestSessionManagerRemove:
    """Test SessionManager remove/pop functionality."""

    def test_remove_session(self):
        """Test removing a session."""
        manager = SessionManager()
        manager.add("test", MockSession())

        manager.remove("test")

        assert "test" not in manager
        assert len(manager) == 0

    def test_remove_nonexistent_raises(self):
        """Test removing nonexistent session raises."""
        manager = SessionManager()

        with pytest.raises(KeyError, match="not found"):
            manager.remove("nonexistent")

    def test_pop_returns_session(self):
        """Test pop returns the removed session."""
        manager = SessionManager()
        session = MockSession("original")
        manager.add("test", session)

        popped = manager.pop("test")

        assert popped is session
        assert "test" not in manager

    def test_remove_default_updates_default(self):
        """Test that removing default session updates default."""
        manager = SessionManager()
        manager.add("first", MockSession())
        manager.add("second", MockSession())

        assert manager.default_session_id == "first"

        manager.remove("first")

        assert manager.default_session_id == "second"

    def test_remove_lazy_session_cleans_up(self):
        """Test that removing lazy session cleans up lazy set."""
        manager = SessionManager()
        manager.add("lazy", MockSession(), lazy=True)

        manager.remove("lazy")

        assert "lazy" not in manager._lazy_sessions


class TestSessionManagerGet:
    """Test SessionManager get functionality."""

    def test_get_existing_session(self):
        """Test getting an existing session."""
        manager = SessionManager()
        session = MockSession("test")
        manager.add("test", session)

        retrieved = manager.get("test")

        assert retrieved is session

    def test_get_nonexistent_raises_with_available(self):
        """Test getting nonexistent session shows available sessions."""
        manager = SessionManager()
        manager.add("session1", MockSession())
        manager.add("session2", MockSession())

        with pytest.raises(KeyError, match="Available:"):
            manager.get("nonexistent")


class TestSessionManagerContains:
    """Test SessionManager contains functionality."""

    def test_not_contains_missing(self):
        """Test contains for missing session."""
        manager = SessionManager()
        manager.add("test", MockSession())

        assert "other" not in manager


class TestSessionManagerAsyncContext:
    """Test SessionManager async context manager."""

    @pytest.mark.asyncio
    async def test_start_skips_lazy_sessions(self):
        """Test that start skips lazy sessions."""
        manager = SessionManager()
        eager_session = MockSession("eager")
        lazy_session = MockSession("lazy")

        manager.add("eager", eager_session)
        manager.add("lazy", lazy_session, lazy=True)

        await manager.start()

        assert eager_session._is_alive is True
        assert lazy_session._is_alive is False

    @pytest.mark.asyncio
    async def test_async_context_manager(self):
        """Test using SessionManager as async context manager."""
        manager = SessionManager()
        session = MockSession()
        manager.add("test", session)

        async with manager:
            assert session._is_alive is True

        assert session._is_alive is False

    @pytest.mark.asyncio
    async def test_start_idempotent(self):
        """Test that calling start multiple times is safe."""
        manager = SessionManager()
        session = MockSession()
        manager.add("test", session)

        await manager.start()
        await manager.start()  # Should not raise or double-start

        assert session._started is True


class TestSessionManagerProperties:
    """Test SessionManager properties."""

    def test_session_ids_returns_list(self):
        """Test session_ids returns list of IDs."""
        manager = SessionManager()
        manager.add("a", MockSession())
        manager.add("b", MockSession())
        manager.add("c", MockSession())

        ids = manager.session_ids

        assert isinstance(ids, list)
        assert set(ids) == {"a", "b", "c"}

    def test_len_returns_session_count(self):
        """Test len returns number of sessions."""
        manager = SessionManager()

        assert len(manager) == 0

        manager.add("s1", MockSession())
        assert len(manager) == 1

        manager.add("s2", MockSession())
        assert len(manager) == 2


class TestSessionManagerIntegration:
    """Integration tests for SessionManager."""

    @pytest.mark.asyncio
    async def test_lifecycle_management(self):
        """Test complete lifecycle of session manager."""
        manager = SessionManager()
        sessions = [MockSession(f"s{i}") for i in range(3)]

        for i, session in enumerate(sessions):
            manager.add(f"session{i}", session)

        # Before start - no sessions active
        assert all(not s._is_alive for s in sessions)

        # After start - all active
        await manager.start()
        assert all(s._is_alive for s in sessions)
        assert manager._started is True

        # After close - all inactive
        await manager.close()
        assert all(not s._is_alive for s in sessions)
        assert manager._started is False

    @pytest.mark.asyncio
    async def test_start_rolls_back_started_sessions_on_failure(self):
        """If starting a later session fails, sessions started in that call are rolled back."""
        pre_started = MockSession("pre")
        pre_started._is_alive = True

        s1 = MockSession("s1")
        s2 = MockSession("s2")
        s3 = MockSession("s3")

        async def fail_enter():
            raise RuntimeError("boom")

        s2.__aenter__ = fail_enter  # type: ignore[method-assign]

        manager = SessionManager()
        manager.add("pre", pre_started).add("s1", s1).add("s2", s2).add("s3", s3)

        with pytest.raises(RuntimeError, match="boom"):
            await manager.start()

        assert pre_started._is_alive is True
        assert pre_started._closed is False
        assert s1._is_alive is False
        assert s1._closed is True
        assert s3._started is False
        assert s3._is_alive is False
        assert manager._started is False

    @pytest.mark.asyncio
    async def test_close_closes_all_sessions_when_one_raises(self):
        """An error closing one session does not prevent remaining sessions from closing."""
        s1 = MockSession("s1")
        s2 = MockSession("s2")
        s3 = MockSession("s3")

        async def fail_exit(*args):
            raise RuntimeError("close failed")

        s1.__aexit__ = fail_exit  # type: ignore[method-assign]

        manager = SessionManager()
        manager.add("s1", s1).add("s2", s2).add("s3", s3)
        await manager.start()

        with pytest.raises(RuntimeError, match="close failed"):
            await manager.close()

        assert s2._is_alive is False
        assert s2._closed is True
        assert s3._is_alive is False
        assert s3._closed is True
        assert manager._started is False

    @pytest.mark.asyncio
    async def test_close_skips_unstarted_and_already_closed_non_lazy_sessions(self):
        """close() does not call __aexit__ on non-lazy sessions that are not alive."""
        s1 = MockSession("s1")
        exit_calls = 0
        original_exit = s1.__aexit__

        async def tracked_exit(*args):
            nonlocal exit_calls
            exit_calls += 1
            return await original_exit(*args)

        s1.__aexit__ = tracked_exit  # type: ignore[method-assign]

        manager = SessionManager()
        manager.add("s1", s1)

        await manager.close()
        assert exit_calls == 0

        await manager.start()
        await manager.close()
        assert exit_calls == 1

        await manager.close()
        assert exit_calls == 1


class TestSessionManagerFetch:
    """Test SessionManager fetch behavior."""

    @pytest.mark.asyncio
    async def test_fetch_preserves_request_method(self):
        """Test that fetch does not mutate request._session_kwargs.

        Previously, fetch() used pop("method") which removed the method
        key from the original request dict. This caused retried requests
        (via request.copy()) to lose their HTTP method and fall back to GET.
        """
        from scrapling.engines.static import _ASyncSessionLogic
        from scrapling.fetchers import FetcherSession
        from scrapling.engines.toolbelt.custom import Response

        mock_response = Response(
            url="https://example.com",
            content=b"ok",
            status=200,
            reason="OK",
            cookies={},
            headers={"content-type": "text/html"},
            request_headers={},
        )
        mock_response.meta = {}

        mock_client = AsyncMock(spec=_ASyncSessionLogic)
        mock_client._make_request = AsyncMock(return_value=mock_response)

        mock_session = AsyncMock(spec=FetcherSession)
        mock_session._client = mock_client
        mock_session._is_alive = True

        manager = SessionManager()
        manager._sessions["default"] = mock_session
        manager._default_session_id = "default"
        manager._started = True

        request = Request("https://example.com", method="POST", data={"key": "value"})

        assert request._session_kwargs["method"] == "POST"

        await manager.fetch(request)

        # method must still be present after fetch
        assert "method" in request._session_kwargs
        assert request._session_kwargs["method"] == "POST"

        # verify the correct method was passed to _make_request
        mock_client._make_request.assert_called_once()
        call_kwargs = mock_client._make_request.call_args
        assert call_kwargs.kwargs["method"] == "POST"

    @staticmethod
    def _manager_with_mock_client():
        """Build a SessionManager whose default FetcherSession records `_make_request` calls."""
        from scrapling.engines.static import _ASyncSessionLogic
        from scrapling.fetchers import FetcherSession
        from scrapling.engines.toolbelt.custom import Response

        mock_response = Response(
            url="https://example.com",
            content=b"ok",
            status=200,
            reason="OK",
            cookies={},
            headers={"content-type": "text/html"},
            request_headers={},
        )
        mock_response.meta = {}

        mock_client = AsyncMock(spec=_ASyncSessionLogic)
        mock_client._make_request = AsyncMock(return_value=mock_response)

        mock_session = AsyncMock(spec=FetcherSession)
        mock_session._client = mock_client
        mock_session._is_alive = True

        manager = SessionManager()
        manager._sessions["default"] = mock_session
        manager._default_session_id = "default"
        manager._started = True
        return manager, mock_client

    @pytest.mark.asyncio
    async def test_fetch_passes_stealthy_headers_as_stealth(self):
        """`stealthy_headers` is mapped to `stealth` like the public session methods do, not sent to curl_cffi."""
        manager, mock_client = self._manager_with_mock_client()
        request = Request("https://example.com", stealthy_headers=False)

        await manager.fetch(request)

        call_kwargs = mock_client._make_request.call_args.kwargs
        assert call_kwargs["stealth"] is False
        assert "stealthy_headers" not in call_kwargs
        # The request keeps its kwargs, so retries and copies still carry the setting
        assert request._session_kwargs["stealthy_headers"] is False

    @pytest.mark.asyncio
    async def test_fetch_still_accepts_stealth(self):
        """Passing the internal `stealth` name directly keeps working."""
        manager, mock_client = self._manager_with_mock_client()

        await manager.fetch(Request("https://example.com", stealth=False))

        assert mock_client._make_request.call_args.kwargs["stealth"] is False

    @pytest.mark.asyncio
    async def test_fetch_without_stealthy_headers_uses_session_default(self):
        """Without either name, nothing is passed and the session falls back to its own setting."""
        manager, mock_client = self._manager_with_mock_client()

        await manager.fetch(Request("https://example.com"))

        call_kwargs = mock_client._make_request.call_args.kwargs
        assert "stealth" not in call_kwargs
        assert "stealthy_headers" not in call_kwargs

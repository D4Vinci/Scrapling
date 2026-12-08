from unittest.mock import AsyncMock, Mock

import pytest

from scrapling.core.ai import ScraplingMCPServer
from scrapling.core.ai import server as server_module
from scrapling.core._types import Any, FollowRedirects
from scrapling.engines import static
from scrapling.engines.toolbelt.custom import Response


@pytest.mark.asyncio
@pytest.mark.parametrize("remote", [False, True])
async def test_mcp_browser_enables_ip_blocking_before_start(remote: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    session = Mock(_block_private_ips=False, start=AsyncMock(), close=AsyncMock())
    started: list[bool] = []
    session.start.side_effect = lambda: started.append(session._block_private_ips)
    factory = Mock(return_value=session)
    monkeypatch.setattr(server_module, "AsyncRemoteSession" if remote else "AsyncStealthySession", factory)
    server = ScraplingMCPServer()
    try:
        await server.browser_open(session_id="browser", cdp_url="http://127.0.0.1:9222" if remote else None)
        assert started == [True]
        assert server._sessions["browser"].session is session
        factory.assert_called_once()
    finally:
        if "browser" in server._sessions:
            await server.close_session("browser")
    session.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_mcp_browser_one_shot_enables_ip_blocking_before_enter(monkeypatch: pytest.MonkeyPatch) -> None:
    response = Response(
        url="http://127.0.0.1/",
        content="<p>ok</p>",
        status=200,
        reason="OK",
        cookies={},
        headers={},
        request_headers={},
    )
    session = AsyncMock(_block_private_ips=False)
    entered: list[bool] = []

    async def enter() -> Any:
        entered.append(session._block_private_ips)
        return session

    session.__aenter__.side_effect = enter
    session.fetch.return_value = response
    monkeypatch.setattr(server_module, "AsyncStealthySession", Mock(return_value=session))
    assert (await ScraplingMCPServer().browser_fetch_once(response.url)).status == 200
    assert entered == [True]
    session.fetch.assert_awaited_once_with(response.url)
    session.__aexit__.assert_awaited_once_with(None, None, None)


@pytest.mark.asyncio
@pytest.mark.parametrize("persistent", [False, True])
async def test_mcp_http_blocks_before_backend_request_when_environment_allows(
    persistent: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(static, "_INTERNAL_REQUESTS", "1")
    assert not static._ASyncSessionLogic()._block_private_ips
    backend = Mock(request=AsyncMock(side_effect=AssertionError("Request must not be sent")), close=AsyncMock())
    monkeypatch.setattr(static, "AsyncCurlSession", Mock(return_value=backend))
    server = ScraplingMCPServer()
    try:
        if persistent:
            await server.open_request_session(session_id="http")
            assert server._sessions["http"].session._client._block_private_ips is True
        with pytest.raises(ValueError, match="Non-public"):
            if persistent:
                await server.session_make_request("http://127.0.0.1/", session_id="http")
            else:
                await server.make_request("http://127.0.0.1/")
    finally:
        if "http" in server._sessions:
            await server.close_session("http")
    backend.request.assert_not_called()
    backend.close.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("persistent", [False, True])
@pytest.mark.parametrize("redirects", [True, False, "safe"])
async def test_mcp_http_preserves_redirect_setting(
    persistent: bool, redirects: FollowRedirects, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(static, "_INTERNAL_REQUESTS", "1")
    response = Response(
        url="https://8.8.8.8/", content="<p>ok</p>", status=200, reason="OK", cookies={}, headers={}, request_headers={}
    )
    backend = Mock(request=AsyncMock(), close=AsyncMock())
    monkeypatch.setattr(static, "AsyncCurlSession", Mock(return_value=backend))
    monkeypatch.setattr(static.ResponseFactory, "from_http_request", Mock(return_value=response))
    server = ScraplingMCPServer()
    try:
        if persistent:
            await server.open_request_session(session_id="http")
            result = await server.session_make_request(response.url, session_id="http", follow_redirects=redirects)
        else:
            result = await server.make_request(response.url, follow_redirects=redirects)
        assert result.status == 200
        backend.request.assert_awaited_once()
        assert backend.request.call_args.kwargs["allow_redirects"] == redirects
    finally:
        if "http" in server._sessions:
            await server.close_session("http")
    backend.close.assert_awaited_once()

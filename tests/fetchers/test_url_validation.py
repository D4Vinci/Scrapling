import os
import socket
import subprocess
import sys
from unittest.mock import AsyncMock, Mock

import pytest

from scrapling.core._types import Any, FollowRedirects
from scrapling.engines import static
from scrapling.engines._browsers import _base, _stealth
from scrapling.engines.toolbelt.custom import Response
from scrapling.fetchers import AsyncFetcher, AsyncStealthySession, Fetcher, FetcherSession, StealthySession
from scrapling.fetchers import requests


@pytest.fixture(autouse=True)
def block_internal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(static, "_INTERNAL_REQUESTS", "0")
    monkeypatch.setattr(_base, "_INTERNAL_REQUESTS", "0")
    monkeypatch.setattr(requests.__FetcherClientInstance__, "_block_private_ips", True)
    monkeypatch.setattr(requests.__AsyncFetcherClientInstance__, "_block_private_ips", True)


@pytest.mark.parametrize("setting", [None, "0", "1", "invalid"])
def test_environment_is_read_at_import(setting: str | None) -> None:
    environment = os.environ.copy()
    environment.pop("SCRAPLING_INTERNAL_REQUESTS", None)
    if setting is not None:
        environment["SCRAPLING_INTERNAL_REQUESTS"] = setting
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from scrapling.engines.static import FetcherClient, AsyncFetcherClient; "
            "from scrapling.engines._browsers._base import SyncSession, AsyncSession; "
            "print([cls()._block_private_ips for cls in (FetcherClient, AsyncFetcherClient, SyncSession, AsyncSession)])",
        ],
        env=environment,
        capture_output=True,
        text=True,
        timeout=15,
    )
    if setting == "invalid":
        assert result.returncode != 0
        assert "SCRAPLING_INTERNAL_REQUESTS must be 0 or 1" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == str([setting == "0"] * 4)


@pytest.mark.asyncio
@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("method", ["get", "post", "put", "delete"])
async def test_http_one_shot_rejects_before_client_creation(
    asynchronous: bool, method: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = Mock(side_effect=AssertionError("Client must not be created"))
    monkeypatch.setattr(static, "AsyncCurlSession" if asynchronous else "CurlSession", factory)
    with pytest.raises(ValueError, match="[Nn]on-public"):
        if asynchronous:
            await getattr(AsyncFetcher, method)("http://127.0.0.1/")
        else:
            getattr(Fetcher, method)("http://127.0.0.1/")
    factory.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("host", ["127.0.0.1", "169.254.169.254", "[::1]"])
async def test_http_session_rejects_before_request(
    asynchronous: bool, host: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = Mock(request=AsyncMock() if asynchronous else Mock(), close=AsyncMock() if asynchronous else Mock())
    monkeypatch.setattr(static, "AsyncCurlSession" if asynchronous else "CurlSession", Mock(return_value=backend))
    lookup = Mock(side_effect=AssertionError("Validation must not resolve DNS"))
    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    if asynchronous:
        async with FetcherSession() as session:
            with pytest.raises(ValueError, match="[Nn]on-public"):
                await session.get(f"http://{host}/")
    else:
        with FetcherSession() as client:
            with pytest.raises(ValueError, match="[Nn]on-public"):
                client.get(f"http://{host}/")
    backend.request.assert_not_called()
    lookup.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("setting", ["0", "1"])
@pytest.mark.parametrize("redirects", [True, False, "safe"])
async def test_http_validation_and_redirect_settings(
    asynchronous: bool, setting: str, redirects: FollowRedirects, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(static, "_INTERNAL_REQUESTS", setting)
    validator = Mock(wraps=static.validate_url)
    monkeypatch.setattr(static, "validate_url", validator)
    response = Response(
        url="https://fixture.test/",
        content="<p>ok</p>",
        status=200,
        reason="OK",
        cookies={},
        headers={},
        request_headers={},
    )
    backend = Mock(request=AsyncMock() if asynchronous else Mock(), close=AsyncMock() if asynchronous else Mock())
    monkeypatch.setattr(static, "AsyncCurlSession" if asynchronous else "CurlSession", Mock(return_value=backend))
    monkeypatch.setattr(static.ResponseFactory, "from_http_request", Mock(return_value=response))
    if asynchronous:
        async with FetcherSession() as session:
            assert await session.get(response.url, follow_redirects=redirects) is response
    else:
        with FetcherSession() as client:
            assert client.get(response.url, follow_redirects=redirects) is response
    if setting == "0":
        validator.assert_called_once_with(response.url)
    else:
        validator.assert_not_called()
    assert backend.request.call_args.kwargs["allow_redirects"] == redirects


@pytest.mark.asyncio
@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("setting", ["0", "1"])
@pytest.mark.parametrize("page_mode", ["new", "reused", "temporary_context"])
async def test_browser_injector_controls_private_ip_routes(
    asynchronous: bool, setting: str, page_mode: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_base, "_INTERNAL_REQUESTS", setting)
    session: Any = _base.AsyncSession() if asynchronous else _base.SyncSession()
    page = Mock()
    if asynchronous:
        page.set_extra_http_headers = AsyncMock()
        page.unroute_all = AsyncMock()
        page.route = AsyncMock()
    context = Mock(new_page=AsyncMock(return_value=page) if asynchronous else Mock(return_value=page))
    session.context = context
    if page_mode == "reused":
        session.page_pool.add_page(page).mark_ready()
    options = {"context": context} if page_mode == "temporary_context" else {}
    if asynchronous:
        await session._get_page(1000, None, False, **options)
    else:
        session._get_page(1000, None, False, **options)
    if page_mode == "reused":
        context.new_page.assert_not_called()
    else:
        context.new_page.assert_called_once()
    if setting == "1":
        page.route.assert_not_called()
        return
    page.route.assert_called_once()
    handler = page.route.call_args.args[1]
    for host, blocked in (("127.0.0.1", True), ("[::1]", True), ("8.8.8.8", False)):
        route = Mock(
            request=Mock(url=f"http://{host}/"),
            abort=AsyncMock() if asynchronous else Mock(),
            fallback=AsyncMock() if asynchronous else Mock(),
        )
        if asynchronous:
            await handler(route)
        else:
            handler(route)
        assert route.abort.call_count == int(blocked)
        assert route.fallback.call_count == int(not blocked)


@pytest.mark.asyncio
@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("host", ["127.0.0.1", "169.254.169.254", "[::1]"])
async def test_browser_fetch_rejects_private_ip_before_page_creation(
    asynchronous: bool, host: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    session: Any = AsyncStealthySession() if asynchronous else StealthySession()
    session._is_alive = True
    page_generator = Mock(side_effect=AssertionError("Page must not be created"))
    monkeypatch.setattr(session, "_page_generator", page_generator)
    with pytest.raises(ValueError, match="[Nn]on-public"):
        if asynchronous:
            await session.fetch(f"http://{host}/")
        else:
            session.fetch(f"http://{host}/")
    page_generator.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("asynchronous", [False, True])
async def test_browser_fetch_skips_url_validation_when_allowed(
    asynchronous: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(_base, "_INTERNAL_REQUESTS", "1")
    validator = Mock(side_effect=AssertionError("Validation must not run"))
    monkeypatch.setattr(_stealth, "validate_url", validator)
    session: Any = AsyncStealthySession() if asynchronous else StealthySession()
    session._is_alive = True
    marker = RuntimeError("reached page_generator")
    monkeypatch.setattr(session, "_page_generator", Mock(side_effect=marker))
    with pytest.raises(RuntimeError, match="reached page_generator"):
        if asynchronous:
            await session.fetch("http://127.0.0.1/")
        else:
            session.fetch("http://127.0.0.1/")
    validator.assert_not_called()

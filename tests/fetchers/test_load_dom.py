from contextlib import asynccontextmanager, contextmanager
from unittest.mock import AsyncMock, MagicMock, call

import pytest

from scrapling.engines._browsers._stealth import AsyncStealthySession, StealthySession
from scrapling.engines.toolbelt.convertor import ResponseFactory


@pytest.mark.parametrize(
    "load_dom,expected",
    [
        (False, [call(state="domcontentloaded")]),
        (True, [call(state="load"), call(state="domcontentloaded")]),
    ],
)
@pytest.mark.parametrize("network_idle", [False, True])
def test_sync_wait_for_page_stability(load_dom, expected, network_idle):
    session = StealthySession()
    page = MagicMock()

    session._wait_for_page_stability(page, load_dom, network_idle)

    expected_calls = list(expected)
    if network_idle:
        expected_calls.append(call("networkidle", timeout=None))
    assert page.wait_for_load_state.call_args_list == expected_calls


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "load_dom,expected",
    [
        (False, [call(state="domcontentloaded")]),
        (True, [call(state="load"), call(state="domcontentloaded")]),
    ],
)
@pytest.mark.parametrize("network_idle", [False, True])
async def test_async_wait_for_page_stability(load_dom, expected, network_idle):
    session = AsyncStealthySession()
    page = MagicMock()
    page.wait_for_load_state = AsyncMock()

    await session._wait_for_page_stability(page, load_dom, network_idle)

    expected_calls = list(expected)
    if network_idle:
        expected_calls.append(call("networkidle", timeout=None))
    assert page.wait_for_load_state.await_args_list == expected_calls


@pytest.mark.parametrize(
    "fetch_kwargs,expected_states",
    [
        ({}, [call(state="domcontentloaded")]),
        ({"load_dom": False}, [call(state="domcontentloaded")]),
        ({"load_dom": True}, [call(state="load"), call(state="domcontentloaded")]),
        (
            {"solve_cloudflare": True},
            [call(state="domcontentloaded"), call(state="domcontentloaded")],
        ),
    ],
)
def test_sync_fetch_wait_until(monkeypatch, fetch_kwargs, expected_states):
    session = StealthySession()
    session._is_alive = True
    page = MagicMock()
    page.goto.return_value = MagicMock()
    page_info = MagicMock(page=page)

    @contextmanager
    def fake_page_generator(*args, **kwargs):
        yield page_info

    monkeypatch.setattr(session, "_page_generator", fake_page_generator)
    monkeypatch.setattr(session, "_cloudflare_solver", MagicMock())
    monkeypatch.setattr(ResponseFactory, "from_playwright_response", staticmethod(lambda *args, **kwargs: "ok"))

    assert session.fetch("https://example.com", **fetch_kwargs) == "ok"
    assert page.goto.call_args.kwargs["wait_until"] == "domcontentloaded"
    assert page.wait_for_load_state.call_args_list == expected_states


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fetch_kwargs,expected_states",
    [
        ({}, [call(state="domcontentloaded")]),
        ({"load_dom": False}, [call(state="domcontentloaded")]),
        ({"load_dom": True}, [call(state="load"), call(state="domcontentloaded")]),
        (
            {"solve_cloudflare": True},
            [call(state="domcontentloaded"), call(state="domcontentloaded")],
        ),
    ],
)
async def test_async_fetch_wait_until(monkeypatch, fetch_kwargs, expected_states):
    session = AsyncStealthySession()
    session._is_alive = True
    page = MagicMock()
    page.goto = AsyncMock(return_value=MagicMock())
    page.wait_for_load_state = AsyncMock()
    page.wait_for_timeout = AsyncMock()
    page_info = MagicMock(page=page)

    @asynccontextmanager
    async def fake_page_generator(*args, **kwargs):
        yield page_info

    monkeypatch.setattr(session, "_page_generator", fake_page_generator)
    monkeypatch.setattr(session, "_cloudflare_solver", AsyncMock())
    monkeypatch.setattr(ResponseFactory, "from_async_playwright_response", staticmethod(AsyncMock(return_value="ok")))

    assert await session.fetch("https://example.com", **fetch_kwargs) == "ok"
    assert page.goto.await_args is not None
    assert page.goto.await_args.kwargs["wait_until"] == "domcontentloaded"
    assert page.wait_for_load_state.await_args_list == expected_states


@pytest.mark.parametrize(
    "fetch_kwargs,expected_referer",
    [
        ({}, None),
        ({"google_search": False}, None),
        ({"google_search": True}, "https://www.google.com/"),
        ({"google_search": True, "extra_headers": {"Referer": "https://custom.example/"}}, None),
    ],
)
def test_sync_fetch_google_referer_default(monkeypatch, fetch_kwargs, expected_referer):
    session = StealthySession()
    session._is_alive = True
    page = MagicMock()
    page.goto.return_value = MagicMock()
    page_info = MagicMock(page=page)

    @contextmanager
    def fake_page_generator(*args, **kwargs):
        yield page_info

    monkeypatch.setattr(session, "_page_generator", fake_page_generator)
    monkeypatch.setattr(ResponseFactory, "from_playwright_response", staticmethod(lambda *args, **kwargs: "ok"))

    assert session.fetch("https://example.com", **fetch_kwargs) == "ok"
    assert page.goto.call_args.kwargs["referer"] == expected_referer


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fetch_kwargs,expected_referer",
    [
        ({}, None),
        ({"google_search": False}, None),
        ({"google_search": True}, "https://www.google.com/"),
        ({"google_search": True, "extra_headers": {"Referer": "https://custom.example/"}}, None),
    ],
)
async def test_async_fetch_google_referer_default(monkeypatch, fetch_kwargs, expected_referer):
    session = AsyncStealthySession()
    session._is_alive = True
    page = MagicMock()
    page.goto = AsyncMock(return_value=MagicMock())
    page.wait_for_load_state = AsyncMock()
    page.wait_for_timeout = AsyncMock()
    page_info = MagicMock(page=page)

    @asynccontextmanager
    async def fake_page_generator(*args, **kwargs):
        yield page_info

    monkeypatch.setattr(session, "_page_generator", fake_page_generator)
    monkeypatch.setattr(ResponseFactory, "from_async_playwright_response", staticmethod(AsyncMock(return_value="ok")))

    assert await session.fetch("https://example.com", **fetch_kwargs) == "ok"
    assert page.goto.await_args is not None
    assert page.goto.await_args.kwargs["referer"] == expected_referer

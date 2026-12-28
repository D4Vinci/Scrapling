import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from unittest.mock import patch, MagicMock
from curl_cffi.curl import CurlError

from scrapling.engines.static import (
    FetcherSession as PublicFetcherSession,
    _SyncSessionLogic as FetcherSession,
    FetcherClient,
)
from scrapling.engines.toolbelt import ProxyRotator


def _start_stub_proxy(label: str) -> tuple[ThreadingHTTPServer, threading.Thread, str]:
    """Start a local HTTP stub proxy that replies directly with its label."""
    payload = label.encode()

    class StubProxyHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            """Return the stub proxy label directly without external network access."""
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args: object) -> None:
            """Silence default stderr request logging."""
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), StubProxyHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, f"http://127.0.0.1:{server.server_address[1]}"


class TestFetcherSession:
    """Test FetcherSession functionality"""

    def test_fetcher_session_creation(self):
        """Test FetcherSession creation"""
        session = FetcherSession(timeout=30, retries=3, stealthy_headers=True)

        assert session._default_timeout == 30
        assert session._default_retries == 3

    def test_fetcher_session_context_manager(self):
        """Test FetcherSession as a context manager"""
        session = FetcherSession()

        with session as s:
            assert s == session
            assert session._curl_session is not None

        # Session should be cleaned up

    def test_fetcher_session_double_enter(self):
        """Test error on double entering"""
        session = FetcherSession()

        with session:
            with pytest.raises(RuntimeError):
                session.__enter__()

    def test_fetcher_client_creation(self):
        """Test FetcherClient creation"""
        client = FetcherClient()

        # Should not have context manager methods
        assert client.__enter__ is None
        assert client.__exit__ is None

    def test_session_level_proxy_is_applied(self):
        """Session-level proxy must reach the request, not be silently dropped (#295)"""
        proxy = "http://10.255.255.1:9999"

        with FetcherSession(proxy=proxy) as session:
            with (
                patch.object(session._curl_session, "request") as mocked_request,
                patch("scrapling.engines.static.ResponseFactory.from_http_request", return_value=MagicMock()),
            ):
                session.get("http://example.com")

            assert mocked_request.call_args.kwargs["proxy"] == proxy

    def test_per_request_proxy_overrides_session_proxy(self):
        """A per-request proxy must take precedence over the session-level proxy"""
        request_proxy = "http://10.255.255.2:9999"

        with FetcherSession(proxy="http://10.255.255.1:9999") as session:
            with (
                patch.object(session._curl_session, "request") as mocked_request,
                patch("scrapling.engines.static.ResponseFactory.from_http_request", return_value=MagicMock()),
            ):
                session.get("http://example.com", proxy=request_proxy)

            assert mocked_request.call_args.kwargs["proxy"] == request_proxy

    def test_proxy_rotates_per_retry_attempt(self):
        """With a rotator, every retry attempt must pull a fresh proxy"""
        rotator = ProxyRotator(["http://p1:8080", "http://p2:8080"])

        with FetcherSession(proxy_rotator=rotator, retries=2, retry_delay=0) as session:
            with (
                patch.object(session._curl_session, "request") as mocked_request,
                patch("scrapling.engines.static.ResponseFactory.from_http_request", return_value=MagicMock()),
            ):
                mocked_request.side_effect = [CurlError("transient"), MagicMock()]
                session.get("http://example.com")

            proxies_used = [call.kwargs["proxy"] for call in mocked_request.call_args_list]
            assert proxies_used == ["http://p1:8080", "http://p2:8080"]

    def test_per_request_proxy_rotator_is_used(self):
        """A per-request proxy_rotator must pick the proxy instead of being forwarded to curl_cffi"""
        rotator = ProxyRotator(["http://p1:8080", "http://p2:8080"])

        with FetcherSession(retries=2, retry_delay=0) as session:
            with (
                patch.object(session._curl_session, "request") as mocked_request,
                patch("scrapling.engines.static.ResponseFactory.from_http_request", return_value=MagicMock()),
            ):
                mocked_request.side_effect = [CurlError("transient"), MagicMock()]
                session.get("http://example.com", proxy_rotator=rotator)

            assert all("proxy_rotator" not in call.kwargs for call in mocked_request.call_args_list)
            proxies_used = [call.kwargs["proxy"] for call in mocked_request.call_args_list]
            assert proxies_used == ["http://p1:8080", "http://p2:8080"]

    @pytest.mark.parametrize(
        "session_kwargs, request_kwargs",
        [
            ({"proxies": {"http": "http://p1:8080"}}, {"proxy_rotator": ProxyRotator(["http://p2:8080"])}),
            ({}, {"proxies": {"http": "http://p1:8080"}, "proxy_rotator": ProxyRotator(["http://p2:8080"])}),
            ({}, {"proxy": "http://p1:8080", "proxy_rotator": ProxyRotator(["http://p2:8080"])}),
            (
                {"proxies": {"http": "http://p1:8080"}},
                {"proxy": "http://p2:8080", "proxy_rotator": ProxyRotator(["http://p3:8080"])},
            ),
            ({"proxy_rotator": ProxyRotator(["http://p2:8080"])}, {"proxies": {"http": "http://p1:8080"}}),
        ],
    )
    def test_proxy_rotator_with_proxies_raises_value_error(self, session_kwargs, request_kwargs):
        """A rotator and a `proxies` dict on the same request must fail like the constructor check, not in curl_cffi"""
        with FetcherSession(**session_kwargs) as session:
            with patch.object(session._curl_session, "request") as mocked_request:
                with pytest.raises(ValueError, match="Cannot use 'proxy_rotator' together with 'proxy' or 'proxies'"):
                    session.get("http://example.com", **request_kwargs)

            mocked_request.assert_not_called()

    def test_fetcher_client_accepts_per_request_proxy_rotator(self):
        """`Fetcher.get(url, proxy_rotator=...)` goes through FetcherClient and must not raise TypeError"""
        rotator = ProxyRotator(["http://p1:8080"])

        with (
            patch("scrapling.engines.static.CurlSession.request") as mocked_request,
            patch("scrapling.engines.static.ResponseFactory.from_http_request", return_value=MagicMock()),
        ):
            FetcherClient().get("http://example.com", proxy_rotator=rotator)

        assert "proxy_rotator" not in mocked_request.call_args.kwargs
        assert mocked_request.call_args.kwargs["proxy"] == "http://p1:8080"

    @pytest.mark.parametrize("retries", [0, -1, None])
    def test_retries_below_one_still_sends_the_request(self, retries):
        """A session-level retries below 1 must still send the request once instead of skipping it"""
        with FetcherSession(retries=retries, retry_delay=0) as session:
            with (
                patch.object(session._curl_session, "request") as mocked_request,
                patch("scrapling.engines.static.ResponseFactory.from_http_request", return_value=MagicMock()),
            ):
                session.get("http://example.com")

            assert mocked_request.call_count == 1

    def test_per_request_retries_below_one_still_sends_the_request(self):
        """A per-request retries of 0 must override the session default without skipping the request"""
        with FetcherSession(retries=3, retry_delay=0) as session:
            with (
                patch.object(session._curl_session, "request") as mocked_request,
                patch("scrapling.engines.static.ResponseFactory.from_http_request", return_value=MagicMock()),
            ):
                session.get("http://example.com", retries=0)

            assert mocked_request.call_count == 1

    def test_request_headers_replace_session_headers_regardless_of_case(self):
        """The server must receive one value per header, the per-request one, whatever the case"""

        class EchoHeaders(BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps(
                    {
                        "user_agent": self.headers.get_all("User-Agent") or [],
                        "authorization": self.headers.get_all("Authorization") or [],
                        "accept": self.headers.get_all("Accept") or [],
                    }
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), EchoHeaders)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        url = f"http://127.0.0.1:{server.server_address[1]}/"
        session_headers = {"User-Agent": "SessionUA/1.0", "Authorization": "Bearer SESSION", "Accept": "text/plain"}
        try:
            with FetcherSession(headers=session_headers) as session:
                lowercase = session.get(url, headers={"user-agent": "RequestUA/2.0", "authorization": "Bearer REQUEST"})
                same_case = session.get(url, headers={"User-Agent": "RequestUA/2.0"})
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

        assert lowercase.json() == {
            "user_agent": ["RequestUA/2.0"],
            "authorization": ["Bearer REQUEST"],
            "accept": ["text/plain"],
        }
        assert same_case.json() == {
            "user_agent": ["RequestUA/2.0"],
            "authorization": ["Bearer SESSION"],
            "accept": ["text/plain"],
        }

    def test_per_request_proxy_overrides_session_proxies(self) -> None:
        """A per-request proxy must override session-level proxies without mutating session defaults"""
        session_proxies = {"http": "http://10.255.255.1:9999"}
        override_proxy = "http://10.255.255.2:9999"

        with FetcherSession(proxies=session_proxies) as session:
            with (
                patch.object(session._curl_session, "request") as mocked_request,
                patch(
                    "scrapling.engines.static.ResponseFactory.from_http_request", return_value=MagicMock()
                ) as mocked_factory,
            ):
                session.get("http://example.com", proxy=override_proxy)
                assert mocked_request.call_args.kwargs["proxy"] == override_proxy
                assert mocked_request.call_args.kwargs["proxies"] == {}
                assert mocked_factory.call_args.kwargs["meta"] == {"proxy": override_proxy}

                session.get("http://example.com")
                assert mocked_request.call_args.kwargs["proxy"] is None
                assert mocked_request.call_args.kwargs["proxies"] == session_proxies
                assert mocked_factory.call_args.kwargs["meta"] == {"proxy": None}

    def test_per_request_proxies_overrides_session_proxy(self) -> None:
        """A per-request proxies dict must override session-level proxy and clear meta['proxy']"""
        session_proxy = "http://10.255.255.1:9999"
        override_proxies = {"http": "http://10.255.255.2:9999"}

        with FetcherSession(proxy=session_proxy) as session:
            with (
                patch.object(session._curl_session, "request") as mocked_request,
                patch(
                    "scrapling.engines.static.ResponseFactory.from_http_request", return_value=MagicMock()
                ) as mocked_factory,
            ):
                session.get("http://example.com", proxies=override_proxies)
                assert mocked_request.call_args.kwargs["proxy"] is None
                assert mocked_request.call_args.kwargs["proxies"] == override_proxies
                assert mocked_factory.call_args.kwargs["meta"] == {"proxy": None}

                session.get("http://example.com")
                assert mocked_request.call_args.kwargs["proxy"] == session_proxy
                assert mocked_request.call_args.kwargs["proxies"] == {}
                assert mocked_factory.call_args.kwargs["meta"] == {"proxy": session_proxy}

    def test_falsy_per_request_proxy_args_preserve_session_defaults(self) -> None:
        """Explicit None/empty per-request proxy arguments must keep falling back to session defaults"""
        session_proxy = "http://10.255.255.1:9999"
        session_proxies = {"http": "http://10.255.255.2:9999"}

        with FetcherSession(proxy=session_proxy) as session:
            with (
                patch.object(session._curl_session, "request") as mocked_request,
                patch("scrapling.engines.static.ResponseFactory.from_http_request", return_value=MagicMock()),
            ):
                session.get("http://example.com", proxy=None)
                assert mocked_request.call_args.kwargs["proxy"] == session_proxy

                session.get("http://example.com", proxies={})
                assert mocked_request.call_args.kwargs["proxy"] == session_proxy
                assert mocked_request.call_args.kwargs["proxies"] == {}

                session.get("http://example.com", proxies=None)
                assert mocked_request.call_args.kwargs["proxy"] == session_proxy
                assert mocked_request.call_args.kwargs["proxies"] is None

        with FetcherSession(proxies=session_proxies) as session:
            with (
                patch.object(session._curl_session, "request") as mocked_request,
                patch("scrapling.engines.static.ResponseFactory.from_http_request", return_value=MagicMock()),
            ):
                session.get("http://example.com", proxy=None)
                assert mocked_request.call_args.kwargs["proxy"] is None
                assert mocked_request.call_args.kwargs["proxies"] == session_proxies

    def test_proxy_and_proxies_override_end_to_end_and_preserve_conflicts(self) -> None:
        """End-to-end curl_cffi requests must honor cross-overrides while preserving same-call/constructor TypeError"""
        session_server, session_thread, session_proxy = _start_stub_proxy("session")
        override_server, override_thread, override_proxy = _start_stub_proxy("override")
        try:
            with PublicFetcherSession(proxies={"http": session_proxy}, retries=1) as session:
                overridden = session.get("http://example.com/", proxy=override_proxy)
                defaulted = session.get("http://example.com/")
                assert overridden.body == b"override"
                assert overridden.meta["proxy"] == override_proxy
                assert defaulted.body == b"session"
                assert defaulted.meta["proxy"] is None

                with pytest.raises(TypeError, match="Cannot specify both 'proxy' and 'proxies'"):
                    session.get("http://example.com/", proxy=override_proxy, proxies={"http": session_proxy})

            with PublicFetcherSession(proxy=session_proxy, retries=1) as session:
                overridden = session.get("http://example.com/", proxies={"http": override_proxy})
                defaulted = session.get("http://example.com/")
                assert overridden.body == b"override"
                assert overridden.meta["proxy"] is None
                assert defaulted.body == b"session"
                assert defaulted.meta["proxy"] == session_proxy

                with pytest.raises(TypeError, match="Cannot specify both 'proxy' and 'proxies'"):
                    session.get("http://example.com/", proxy=override_proxy, proxies={"http": session_proxy})

            with PublicFetcherSession(proxy=session_proxy, proxies={"http": override_proxy}, retries=1) as session:
                with pytest.raises(TypeError, match="Cannot specify both 'proxy' and 'proxies'"):
                    session.get("http://example.com/")
        finally:
            for server, thread in ((session_server, session_thread), (override_server, override_thread)):
                server.shutdown()
                server.server_close()
                thread.join()

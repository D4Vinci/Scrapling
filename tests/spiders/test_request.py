"""Tests for the Request class."""

import json
import pickle
from hashlib import sha1
from io import BytesIO
from pathlib import Path
from wsgiref.util import request_uri

import pytest
from pytest_httpbin.serve import Server

from scrapling.spiders import Spider
from scrapling.spiders.request import Request
from scrapling.spiders.scheduler import Scheduler
from scrapling.engines.toolbelt.custom import Response
from scrapling.core._types import Any, Dict, AsyncGenerator


class TestRequestCreation:
    """Test Request initialization and basic attributes."""

    def test_basic_request_creation(self):
        """Test creating a request with just a URL."""
        request = Request("https://example.com")

        assert request.url == "https://example.com"
        assert request.sid == ""
        assert request.callback is None
        assert request.priority == 0
        assert request.dont_filter is False
        assert request.meta == {}
        assert request._retry_count == 0
        assert request._session_kwargs == {}

    def test_request_with_all_parameters(self):
        """Test creating a request with all parameters."""

        async def my_callback(response) -> AsyncGenerator[Dict[str, Any] | Request | None, None]:
            yield {"test": "data"}

        request = Request(
            url="https://example.com/page",
            sid="my_session",
            callback=my_callback,
            priority=10,
            dont_filter=True,
            meta={"key": "value"},
            _retry_count=2,
            proxy="http://proxy:8080",
            timeout=30,
        )

        assert request.url == "https://example.com/page"
        assert request.sid == "my_session"
        assert request.callback == my_callback
        assert request.priority == 10
        assert request.dont_filter is True
        assert request.meta == {"key": "value"}
        assert request._retry_count == 2
        assert request._session_kwargs == {"proxy": "http://proxy:8080", "timeout": 30}

    def test_request_meta_default_is_empty_dict(self):
        """Test that meta defaults to empty dict, not shared reference."""
        r1 = Request("https://example.com")
        r2 = Request("https://example.com")

        r1.meta["key"] = "value"

        assert r1.meta == {"key": "value"}
        assert r2.meta == {}


class TestRequestProperties:
    """Test Request computed properties."""

    def test_domain_extraction(self):
        """Test domain property extracts netloc correctly."""
        request = Request("https://www.example.com/path/page.html?query=1")
        assert request.domain == "www.example.com"

    def test_domain_with_port(self):
        """Test domain extraction with port number."""
        request = Request("http://localhost:8080/api")
        assert request.domain == "localhost:8080"

    def test_domain_with_subdomain(self):
        """Test domain extraction with subdomains."""
        request = Request("https://api.v2.example.com/endpoint")
        assert request.domain == "api.v2.example.com"

    def test_fingerprint_returns_bytes(self):
        """Test fingerprint generation returns bytes."""
        request = Request("https://example.com")
        fp = request.update_fingerprint()
        assert isinstance(fp, bytes)
        assert len(fp) == 20  # SHA1 produces 20 bytes

    def test_fingerprint_is_deterministic(self):
        """Test same request produces same fingerprint."""
        r1 = Request("https://example.com", data={"key": "value"})
        r2 = Request("https://example.com", data={"key": "value"})
        assert r1.update_fingerprint() == r2.update_fingerprint()

    @pytest.mark.parametrize("field", ["data", "content"])
    @pytest.mark.parametrize("extra", [{}, {"json": False}])
    def test_rejects_streams_without_inspecting_them(self, field, extra):
        class UntouchedStream(BytesIO):
            def fail(self, *args, **kwargs):
                raise AssertionError("Body validation inspected the stream")

            read = seek = tell = getvalue = __iter__ = __repr__ = fail

        with UntouchedStream(b"alpha") as stream:
            options: dict[str, Any] = {field: stream, **extra}
            with pytest.raises(TypeError, match="bytes"):
                Request("https://example.com", method="POST", **options)
            request = Request("https://example.com", method="POST")
            request._session_kwargs.update(options)
            with pytest.raises(TypeError, match="bytes"):
                request.copy()

    def test_fingerprint_different_urls(self):
        """Test different URLs produce different fingerprints."""
        r1 = Request("https://example.com/page1")
        r2 = Request("https://example.com/page2")
        assert r1.update_fingerprint() != r2.update_fingerprint()

    @pytest.mark.parametrize("payload", [{}, [], False, 0, ""])
    def test_fingerprint_preserves_falsy_json_bodies(self, payload):
        url = "https://example.com/api"
        json_request = Request(url, method="POST", json=payload)
        empty_request = Request(url, method="POST")
        assert json_request.update_fingerprint() != empty_request.update_fingerprint()

    def test_fingerprint_distinguishes_empty_json_values(self):
        payloads: tuple[Any, ...] = ({}, [], False, 0, "")
        fingerprints = {
            Request("https://example.com/api", method="POST", json=payload).update_fingerprint() for payload in payloads
        }
        assert len(fingerprints) == 5

    def test_fingerprint_include_kwargs_uses_kwarg_values(self):
        """Test kwargs with different values produce different fingerprints."""
        r1 = Request("https://example.com", timeout=1)
        r2 = Request("https://example.com", timeout=2)

        assert r1.update_fingerprint(include_kwargs=True) != r2.update_fingerprint(include_kwargs=True)

    def test_fingerprint_include_kwargs_handles_non_primitive_values(self):
        class _Opaque:
            def __repr__(self) -> str:
                return "_Opaque(stable)"

        opaque = _Opaque()
        r1 = Request("https://example.com", proxies={"http": "p1"}, custom=opaque)
        r2 = Request("https://example.com", proxies={"http": "p1"}, custom=opaque)
        r3 = Request("https://example.com", proxies={"http": "p2"}, custom=opaque)

        fp1 = r1.update_fingerprint(include_kwargs=True)
        r2._fp = None
        fp2 = r2.update_fingerprint(include_kwargs=True)
        fp3 = r3.update_fingerprint(include_kwargs=True)

        assert fp1 == fp2
        assert fp1 != fp3

    def test_fingerprint_include_headers_preserves_header_value_case(self):
        """Test header values are fingerprinted without lowercasing."""
        r1 = Request("https://example.com", headers={"X-Test": "A"})
        r2 = Request("https://example.com", headers={"X-Test": "a"})

        assert r1.update_fingerprint(include_headers=True) != r2.update_fingerprint(include_headers=True)

    def test_fingerprint_include_headers_order_independent(self):
        """Test header order does not affect request fingerprint."""
        r1 = Request("https://example.com", headers={"Accept": "text/html", "User-Agent": "x"})
        r2 = Request("https://example.com", headers={"User-Agent": "x", "Accept": "text/html"})

        assert r1.update_fingerprint(include_headers=True) == r2.update_fingerprint(include_headers=True)

    def test_fingerprint_include_headers_includes_extra_headers_with_headers(self) -> None:
        """Test extra_headers is not shadowed when headers is also non-empty."""
        r_en = Request(
            "https://example.com",
            headers={"referer": "https://example.com/list"},
            extra_headers={"Accept-Language": "en-US", "referer": "https://example.com/list"},
        )
        r_fr = Request(
            "https://example.com",
            headers={"referer": "https://example.com/list"},
            extra_headers={"Accept-Language": "fr-FR", "referer": "https://example.com/list"},
        )
        r_reordered = Request(
            "https://example.com",
            headers={"referer": "https://example.com/list"},
            extra_headers={"referer": "https://example.com/list", "accept-language": "en-US"},
        )
        r_lower_val = Request(
            "https://example.com",
            headers={"referer": "https://example.com/list"},
            extra_headers={"Accept-Language": "en-us", "referer": "https://example.com/list"},
        )
        r_plain = Request(
            "https://example.com",
            headers={"referer": "https://example.com/list"},
            extra_headers={"referer": "https://example.com/list"},
        )
        r_only_headers = Request("https://example.com", headers={"referer": "https://example.com/list"})
        r_only_extra = Request("https://example.com", extra_headers={"referer": "https://example.com/list"})

        assert r_en.update_fingerprint(include_headers=True) != r_fr.update_fingerprint(include_headers=True)
        assert r_en.update_fingerprint(include_headers=True) != r_plain.update_fingerprint(include_headers=True)
        assert r_en.update_fingerprint(include_headers=True) != r_lower_val.update_fingerprint(include_headers=True)
        assert r_en.update_fingerprint(include_headers=True) == r_reordered.update_fingerprint(include_headers=True)
        assert r_plain.update_fingerprint(include_headers=True) == r_only_headers.update_fingerprint(
            include_headers=True
        )
        assert r_plain.update_fingerprint(include_headers=True) == r_only_extra.update_fingerprint(include_headers=True)

    def test_fingerprint_include_headers_distinguishes_header_sources_and_conflicts(self) -> None:
        """Test headers and extra_headers keep source identity and conflicting values distinct."""
        requests = [
            Request("https://example.com", headers={"X-Test": "1"}, extra_headers={"x-test": "A"}),
            Request("https://example.com", headers={"X-Test": "2"}, extra_headers={"x-test": "A"}),
            Request("https://example.com", headers={"X-Test": "1"}, extra_headers={"x-test": "B"}),
            Request("https://example.com", headers={"X-Test": "A"}, extra_headers={"x-test": "A"}),
            Request(
                "https://example.com",
                headers={"X-Test": "1", "referer": "https://example.com/page"},
                extra_headers={"referer": "https://example.com/page"},
            ),
            Request(
                "https://example.com",
                headers={"referer": "https://example.com/page"},
                extra_headers={"X-Test": "1", "referer": "https://example.com/page"},
            ),
            Request(
                "https://example.com",
                headers={"X-Test": "1", "referer": "https://example.com/page"},
                extra_headers={"X-Test": "1", "referer": "https://example.com/page"},
            ),
        ]

        fingerprints = {request.update_fingerprint(include_headers=True) for request in requests}
        assert len(fingerprints) == len(requests)

    def test_fingerprint_includes_params(self):
        r1 = Request("https://example.com/p?a=1", params={"skip": 1})
        r2 = Request("https://example.com/p?a=1", params={"skip": 2})
        r3 = Request("https://example.com/p?skip=2&a=1")

        assert r1.update_fingerprint() != r2.update_fingerprint()
        assert r2.update_fingerprint() == r3.update_fingerprint()

    def test_fingerprint_params_override_existing_query_key(self):
        r1 = Request("https://example.com/p?skip=0", params={"skip": 1})
        r2 = Request("https://example.com/p?skip=1")

        assert r1.update_fingerprint() == r2.update_fingerprint()

    def test_fingerprint_params_keep_fragment(self):
        r1 = Request("https://example.com/p#top", params={"skip": 1})
        r2 = Request("https://example.com/p?skip=1#top")
        r3 = Request("https://example.com/p#top")

        assert r1.update_fingerprint(keep_fragments=True) == r2.update_fingerprint(keep_fragments=True)
        assert r1.update_fingerprint() != r3.update_fingerprint()

    def test_fingerprint_params_bool_and_list_values(self):
        r1 = Request("https://example.com/p", params={"flag": True, "tag": ["x", "y"]})
        r2 = Request("https://example.com/p?flag=true&tag=x&tag=y")

        assert r1.update_fingerprint() == r2.update_fingerprint()


class TestRequestCopy:
    """Test Request copy functionality."""

    def test_copy_creates_independent_request(self):
        """Test that copy creates a new independent request."""

        async def callback(response) -> AsyncGenerator[Dict[str, Any] | Request | None, None]:
            yield None

        original = Request(
            url="https://example.com",
            sid="session",
            callback=callback,
            priority=5,
            dont_filter=True,
            meta={"original": True},
            _retry_count=1,
            proxy="http://proxy:8080",
        )

        copied = original.copy()

        # Check all values are copied
        assert copied.url == original.url
        assert copied.sid == original.sid
        assert copied.callback == original.callback
        assert copied.priority == original.priority
        assert copied.dont_filter == original.dont_filter
        assert copied.meta == original.meta
        assert copied._retry_count == original._retry_count
        assert copied._session_kwargs == original._session_kwargs

        # Check they are different objects
        assert copied is not original
        assert copied.meta is not original.meta  # Meta should be a copy

    def test_copy_meta_is_independent(self):
        """Test that modifying copied meta doesn't affect original."""
        original = Request("https://example.com", meta={"key": "original"})
        copied = original.copy()

        copied.meta["key"] = "modified"
        copied.meta["new_key"] = "new_value"

        assert original.meta == {"key": "original"}
        assert copied.meta == {"key": "modified", "new_key": "new_value"}


class TestRequestComparison:
    """Test Request comparison operators."""

    def test_priority_less_than(self):
        """Test less than comparison by priority."""
        low_priority = Request("https://example.com/1", priority=1)
        high_priority = Request("https://example.com/2", priority=10)

        assert low_priority < high_priority
        assert not high_priority < low_priority

    def test_priority_greater_than(self):
        """Test greater than comparison by priority."""
        low_priority = Request("https://example.com/1", priority=1)
        high_priority = Request("https://example.com/2", priority=10)

        assert high_priority > low_priority
        assert not low_priority > high_priority

    def test_equality_by_fingerprint(self):
        """Test equality comparison by fingerprint."""
        r1 = Request("https://example.com")
        r2 = Request("https://example.com")
        r3 = Request("https://example.com/other")

        # Generate fingerprints first (required for equality)
        r1.update_fingerprint()
        r2.update_fingerprint()
        r3.update_fingerprint()

        assert r1 == r2
        assert r1 != r3

    def test_equality_different_priorities_same_fingerprint(self):
        """Test requests with same fingerprint are equal despite different priorities."""
        r1 = Request("https://example.com", priority=1)
        r2 = Request("https://example.com", priority=100)

        # Generate fingerprints first
        r1.update_fingerprint()
        r2.update_fingerprint()

        assert r1 == r2  # Same fingerprint means equal

    def test_comparison_with_non_request(self):
        """Test comparison with non-Request types returns NotImplemented."""
        request = Request("https://example.com")

        assert request.__lt__("not a request") == NotImplemented
        assert request.__gt__("not a request") == NotImplemented
        assert request.__eq__("not a request") == NotImplemented


class TestRequestStringRepresentation:
    """Test Request string representations."""

    def test_str_returns_url(self):
        """Test __str__ returns the URL."""
        request = Request("https://example.com/page")
        assert str(request) == "https://example.com/page"

    def test_repr_without_callback(self):
        """Test __repr__ without callback."""
        request = Request("https://example.com", priority=5)
        repr_str = repr(request)

        assert "Request" in repr_str
        assert "https://example.com" in repr_str
        assert "priority=5" in repr_str
        assert "callback=None" in repr_str

    def test_repr_with_callback(self):
        """Test __repr__ with named callback."""

        async def my_custom_callback(response) -> AsyncGenerator[Dict[str, Any] | Request | None, None]:
            yield None

        request = Request("https://example.com", callback=my_custom_callback)
        repr_str = repr(request)

        assert "callback=my_custom_callback" in repr_str


class TestRequestPickling:
    """Test Request serialization for checkpointing."""

    def test_unpickle_rejects_legacy_stream_body(self):
        with BytesIO(b"prefixalpha") as stream:
            stream.seek(6)
            request = Request("https://example.com", method="POST")
            request._session_kwargs["content"] = stream
            request._fp = b"legacy"
            with pytest.raises(TypeError, match="bytes"):
                pickle.loads(pickle.dumps(request))
            assert stream.tell() == 6

    def test_pickle_without_callback(self):
        """Test pickling request without callback."""
        original = Request(
            url="https://example.com",
            sid="session",
            priority=5,
            meta={"key": "value"},
        )

        pickled = pickle.dumps(original)
        restored = pickle.loads(pickled)

        assert restored.url == original.url
        assert restored.sid == original.sid
        assert restored.priority == original.priority
        assert restored.meta == original.meta
        assert restored.callback is None

    def test_pickle_with_callback_stores_name(self):
        """Test that callback name is stored when pickling."""

        async def parse_page(response) -> AsyncGenerator[Dict[str, Any] | Request | None, None]:
            yield {"data": "test"}

        original = Request("https://example.com", callback=parse_page)

        # Check getstate stores callback name
        state = original.__getstate__()
        assert state["_callback_name"] == "parse_page"
        assert state["callback"] is None

    def test_pickle_with_none_callback(self):
        """Test pickling with None callback."""
        original = Request("https://example.com", callback=None)

        state = original.__getstate__()
        assert state["_callback_name"] is None
        assert state["callback"] is None

    def test_setstate_stores_callback_name(self):
        """Test that setstate correctly handles callback name."""
        request = Request("https://example.com")
        state: dict[str, Any] = {
            "url": "https://example.com",
            "sid": "",
            "callback": None,
            "priority": 0,
            "dont_filter": False,
            "meta": {},
            "_retry_count": 0,
            "_session_kwargs": {},
            "_callback_name": "custom_parse",
        }

        request.__setstate__(state)

        assert hasattr(request, "_callback_name")
        assert request._callback_name == "custom_parse"

    def test_pickle_roundtrip_preserves_session_kwargs(self):
        """Test that session kwargs are preserved through pickle."""
        original = Request(
            "https://example.com",
            proxy="http://proxy:8080",
            timeout=30,
            headers={"User-Agent": "test"},
        )

        pickled = pickle.dumps(original)
        restored = pickle.loads(pickled)

        assert restored._session_kwargs == {
            "proxy": "http://proxy:8080",
            "timeout": 30,
            "headers": {"User-Agent": "test"},
        }


class TestRequestRestoreCallback:
    """Test callback restoration from spider."""

    def test_restore_callback_from_spider(self):
        """Test restoring callback from spider instance."""

        class MockSpider:
            async def parse(self, response) -> AsyncGenerator[Dict[str, Any] | Request | None, None]:
                yield None

            async def parse_detail(self, response) -> AsyncGenerator[Dict[str, Any] | Request | None, None]:
                yield {"detail": True}

        spider = MockSpider()
        request = Request("https://example.com")
        request._callback_name = "parse_detail"

        request._restore_callback(spider)  # type: ignore[arg-type]

        assert request.callback == spider.parse_detail
        assert not hasattr(request, "_callback_name")

    def test_restore_callback_falls_back_to_parse(self):
        """Test that missing callback falls back to spider.parse."""

        class MockSpider:
            async def parse(self, response) -> AsyncGenerator[Dict[str, Any] | Request | None, None]:
                yield None

        spider = MockSpider()
        request = Request("https://example.com")
        request._callback_name = "nonexistent_method"

        request._restore_callback(spider)  # type: ignore[arg-type]

        assert request.callback == spider.parse
        assert not hasattr(request, "_callback_name")

    def test_restore_callback_with_none_name(self):
        """Test restore callback when _callback_name is None."""

        class MockSpider:
            async def parse(self, response) -> AsyncGenerator[Dict[str, Any] | Request | None, None]:
                yield None

        spider = MockSpider()
        request = Request("https://example.com")
        request._callback_name = None

        request._restore_callback(spider)  # type: ignore[arg-type]

        # Should clean up _callback_name attribute
        assert not hasattr(request, "_callback_name")

    def test_restore_callback_without_callback_name_attr(self):
        """Test restore callback when _callback_name attribute doesn't exist."""

        class MockSpider:
            async def parse(self, response) -> AsyncGenerator[Dict[str, Any] | Request | None, None]:
                yield None

        spider = MockSpider()
        request = Request("https://example.com")
        # Don't set _callback_name

        # Should not raise an error
        request._restore_callback(spider)  # type: ignore[arg-type]


class TestResponseFollow:
    def _response(self, request: Request | None = None) -> Response:
        response = Response(
            url=request.url if request else "https://example.com/page",
            content=b"",
            status=200,
            reason="OK",
            cookies={},
            headers={},
            request_headers={},
        )
        response.request = request
        return response

    @pytest.mark.parametrize("url", ["/next", "https://other.example/next", "http://example.com/next"])
    def test_follow_does_not_inherit_request_options(self, url: str) -> None:
        parent = Request(
            "https://example.com/login",
            method="POST",
            data={"username": "admin", "password": "secret"},
            json={"key": "value"},
            params={"page": "1"},
            content=b"secret body",
            headers={"Authorization": "Bearer secret", "Cookie": "session=secret", "Content-Length": "15"},
            extra_headers={"Authorization": "Bearer browser-secret", "X-Api-Key": "secret"},
            cookies={"session": "secret"},
            auth=("admin", "secret"),
            proxy="http://proxy:8080",
            timeout=30,
            page_action=lambda page: None,
            future_option={"secret": "not copied"},
        )

        followed = self._response(parent).follow(url, referer_flow=False)

        assert followed._session_kwargs == {}
        assert parent._session_kwargs["headers"]["Authorization"] == "Bearer secret"
        assert parent._session_kwargs["extra_headers"]["X-Api-Key"] == "secret"

    @pytest.mark.parametrize("kwargs", [{}, {"sid": "", "callback": None, "priority": None}])
    def test_follow_inherits_routing_with_fresh_metadata_and_options(self, kwargs: dict[str, Any]) -> None:
        async def callback(response: Response) -> AsyncGenerator[Dict[str, Any], None]:
            yield {"url": response.url}

        parent = Request(
            "https://example.com/page",
            sid="private",
            callback=callback,
            priority=99,
            dont_filter=True,
            meta={"request_secret": "secret"},
            _retry_count=2,
        )
        response = self._response(parent)
        response.meta = {"response_secret": "secret"}

        followed = response.follow("next?q=2", referer_flow=False, **kwargs)

        assert followed.url == "https://example.com/next?q=2"
        assert followed.sid == "private"
        assert followed.callback is callback
        assert followed.priority == 99
        assert followed.dont_filter is False
        assert followed.meta == {}
        assert followed._retry_count == 0

    @pytest.mark.parametrize("attached_request", [None, object()])
    def test_follow_requires_an_attached_request(self, attached_request: Any) -> None:
        response = self._response()
        response.request = attached_request

        with pytest.raises(TypeError, match=r"^This response has no request set yet\.$"):
            response.follow("/next")

    def test_follow_keeps_explicit_request_fields(self) -> None:
        async def callback(response: Response) -> AsyncGenerator[Dict[str, Any], None]:
            yield {"url": response.url}

        async def parent_callback(response: Response) -> AsyncGenerator[Dict[str, Any], None]:
            yield {"parent": response.url}

        parent = Request(
            "https://example.com/page", sid="private", callback=parent_callback, priority=99, meta={"old": "secret"}
        )
        meta = {"page": 2}

        followed = self._response(parent).follow(
            "/next", sid="public", callback=callback, priority=0, dont_filter=True, meta=meta
        )

        assert followed.sid == "public"
        assert followed.callback is callback
        assert followed.priority == 0
        assert followed.dont_filter is True
        assert followed.meta == meta == {"page": 2}
        followed.meta["page"] = 3
        assert meta == {"page": 2}

    def test_follow_to_another_host_is_a_plain_get(self):
        parent = Request(
            "https://example.com/login",
            method="POST",
            data={"username": "admin", "password": "secret"},
            params={"page": "1"},
            proxy="http://proxy:8080",
        )

        followed = self._response(parent).follow("https://httpbin.org/anything?page=2")

        assert followed.url == "https://httpbin.org/anything?page=2"
        assert followed._session_kwargs == {
            "headers": {"referer": "https://example.com/login"},
            "extra_headers": {"referer": "https://example.com/login"},
            "google_search": False,
        }

    @pytest.mark.parametrize(
        "override",
        [
            {"method": "POST", "data": {"q": "books"}},
            {"method": "POST", "json": {"q": "books"}},
            {"params": {"q": "books"}},
            {"content": b"explicit body"},
            {"headers": {"Authorization": "Bearer explicit", "referer": "https://explicit.example/"}},
            {"extra_headers": {"Authorization": "Bearer explicit"}, "google_search": True},
            {"cookies": {"session": "explicit"}, "auth": ("user", "explicit")},
            {"proxy": "http://explicit:8080", "timeout": 5},
        ],
    )
    def test_follow_keeps_explicit_overrides(self, override):
        parent = Request("https://example.com/login", method="POST", data={"password": "secret"})

        followed = self._response(parent).follow("/search", referer_flow=False, **override)

        assert followed._session_kwargs == override

    @pytest.mark.parametrize("header_key", ["headers", "extra_headers"])
    def test_follow_adds_referer_without_mutating_explicit_headers(self, header_key: str) -> None:
        headers = {"X-Token": "explicit", "referer": "https://previous.example/"}
        parent = Request("https://example.com/page", headers={"Authorization": "Bearer secret"})
        kwargs: dict[str, Any] = {header_key: headers}

        followed = self._response(parent).follow("/next", **kwargs)

        assert followed._session_kwargs[header_key] == {"X-Token": "explicit", "referer": parent.url}
        assert headers == {"X-Token": "explicit", "referer": "https://previous.example/"}
        assert parent._session_kwargs["headers"] == {"Authorization": "Bearer secret"}

    def test_follow_accepts_none_headers_with_referer_flow(self) -> None:
        followed = self._response(Request("https://example.com/page")).follow("/next", headers=None, extra_headers=None)

        assert followed._session_kwargs == {
            "headers": {"referer": "https://example.com/page"},
            "extra_headers": {"referer": "https://example.com/page"},
            "google_search": False,
        }

    def test_follow_drops_all_inherited_headers(self):
        parent = Request(
            "https://example.com/login",
            method="POST",
            data={"password": "secret"},
            headers={"Content-Length": "15", "X-Token": "abc"},
            extra_headers={"content-length": "15"},
        )

        followed = self._response(parent).follow("/search", referer_flow=False)

        assert followed._session_kwargs == {}
        assert parent._session_kwargs["headers"] == {"Content-Length": "15", "X-Token": "abc"}

    def test_follow_keeps_explicit_content_length(self):
        parent = Request("https://example.com/login", method="POST", headers={"Content-Length": "15"})

        followed = self._response(parent).follow(
            "/search", referer_flow=False, method="POST", data="q=books", headers={"Content-Length": "7"}
        )

        assert followed._session_kwargs == {"method": "POST", "data": "q=books", "headers": {"Content-Length": "7"}}

    @pytest.mark.asyncio
    async def test_follow_extra_headers_not_dropped_by_scheduler_dedup(self) -> None:
        """Test Scheduler with include_headers distinguishes response.follow() header sources and values."""
        response = self._response(Request("https://example.com/page"))
        scheduler = Scheduler(include_headers=True)

        req_en = response.follow("/next", extra_headers={"Accept-Language": "en"})
        req_fr = response.follow("/next", extra_headers={"Accept-Language": "fr"})
        req_http_en = response.follow("/next", headers={"Accept-Language": "en"})
        req_both_en = response.follow(
            "/next", headers={"Accept-Language": "en"}, extra_headers={"Accept-Language": "en"}
        )
        req_default = response.follow("/next")
        req_en_dup = response.follow("/next", extra_headers={"Accept-Language": "en"})
        req_default_manual = Request("https://example.com/next", headers={"referer": "https://example.com/page"})

        assert await scheduler.enqueue(req_en) is True
        assert await scheduler.enqueue(req_fr) is True
        assert await scheduler.enqueue(req_http_en) is True
        assert await scheduler.enqueue(req_both_en) is True
        assert await scheduler.enqueue(req_default) is True
        assert await scheduler.enqueue(req_en_dup) is False
        assert await scheduler.enqueue(req_default_manual) is False
        assert len(scheduler) == 5


def test_prepared_bodies_use_dedup_and_cache(tmp_path: Path):
    received = []
    multipart = b'--end\r\nContent-Disposition: form-data; name="file"; filename="a.txt"\r\n\r\nalpha\r\n--end--\r\n'
    bodies: list[tuple[dict[str, Any], bytes]] = [
        ({"content": b"alpha"}, b"alpha"),
        ({"content": b"beta"}, b"beta"),
        ({"data": {"tag": ["a", "b"]}}, b"tag=a&tag=b"),
        ({"data": {"tag": []}}, b""),
        ({"data": "ignored", "json": False}, b"false"),
        ({"json": {"city": "café"}}, rb'{"city":"caf\u00e9"}'),
        ({"content": multipart, "headers": {"Content-Type": "multipart/form-data; boundary=end"}}, multipart),
    ]

    def receive(environ, start_response):
        body = environ["wsgi.input"].read(int(environ["CONTENT_LENGTH"] or 0))
        received.append((environ["HTTP_X_REQUEST_ID"], body))
        fields = {"method": "POST", "url": request_uri(environ), "sid": "default", "body": body.hex()}
        fingerprint = sha1(json.dumps(fields, sort_keys=True, separators=(",", ":")).encode(), usedforsecurity=False)
        start_response("200 OK", [("Content-Type", "text/plain")])
        return [fingerprint.hexdigest().encode()]

    class BodySpider(Spider):
        name = "prepared_bodies"
        development_mode = True
        development_cache_dir = str(tmp_path)
        concurrent_requests = 1

        async def start_requests(self) -> AsyncGenerator[Request, None]:
            for index, (options, body) in enumerate(bodies):
                for duplicate in (False, True):
                    kwargs: dict[str, Any] = {"content": body} if duplicate else options.copy()
                    kwargs["headers"] = {**options.get("headers", {}), "X-Request-ID": f"{index}-{duplicate}"}
                    yield Request(server.url + "/upload", method="POST", **kwargs)

        async def parse(self, response: Response) -> AsyncGenerator[dict, None]:
            assert response.request is not None
            yield {"matches": response.request.update_fingerprint().hex() == response.body.decode()}

    with Server(application=receive) as server:
        for run in range(2):
            received.clear()
            result = BodySpider().start()
            assert received == (
                [(f"{index}-False", body) for index, (_, body) in enumerate(bodies)] if run == 0 else []
            )
            assert result.items == [{"matches": True}] * len(bodies)
            assert result.stats.cache_hits == run * len(bodies)
            assert result.stats.cache_misses == (1 - run) * len(bodies)
            assert len(list(tmp_path.glob("*.json"))) == len(bodies)

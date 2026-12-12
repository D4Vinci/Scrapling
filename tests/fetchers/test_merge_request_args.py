"""Tests for _merge_request_args to ensure browser-only kwargs are excluded.

Regression tests for https://github.com/D4Vinci/Scrapling/issues/247
"""

from contextlib import ExitStack, closing
from io import BytesIO
from inspect import isawaitable

import pytest
from curl_cffi import Curl, CurlMime
from pytest_httpbin.serve import Server

from scrapling.core._types import Any
from scrapling.engines.static import FetcherClient
from scrapling.fetchers import AsyncFetcher, Fetcher, FetcherSession
from scrapling.spiders import Request


class TestHeadersMergeIsCaseInsensitive:
    """A per-request header replaces a session header whose name only differs by case."""

    URL = "https://example.com"

    def _merge(self, session_headers, request_headers, **extra):
        client = FetcherClient(headers=session_headers, **extra)
        return client._headers_job(self.URL, request_headers, False, True)

    def test_lowercase_request_header_replaces_session_header(self):
        headers = self._merge(
            {"User-Agent": "SessionUA/1.0", "Authorization": "Bearer SESSION"},
            {"user-agent": "RequestUA/2.0", "authorization": "Bearer REQUEST"},
        )
        assert headers == {"user-agent": "RequestUA/2.0", "authorization": "Bearer REQUEST"}

    def test_uppercase_request_header_replaces_lowercase_session_header(self):
        headers = self._merge({"x-token": "session"}, {"X-Token": "request"})
        assert headers == {"X-Token": "request"}

    def test_same_case_override_still_works(self):
        headers = self._merge({"User-Agent": "SessionUA/1.0"}, {"User-Agent": "RequestUA/2.0"})
        assert headers == {"User-Agent": "RequestUA/2.0"}

    def test_session_headers_not_overridden_are_kept_in_order(self):
        headers = self._merge(
            {"Accept": "text/html", "User-Agent": "SessionUA/1.0", "X-Trace": "1"},
            {"user-agent": "RequestUA/2.0", "X-New": "2"},
        )
        assert list(headers.items()) == [
            ("Accept", "text/html"),
            ("X-Trace", "1"),
            ("user-agent", "RequestUA/2.0"),
            ("X-New", "2"),
        ]

    def test_mixed_case_duplicates_inside_request_are_left_alone(self):
        headers = self._merge({}, {"X-Dup": "a", "x-dup": "b"})
        assert headers == {"X-Dup": "a", "x-dup": "b"}

    def test_stealth_does_not_overwrite_user_header_of_any_case(self):
        client = FetcherClient(headers={"Accept-Language": "fr"})
        headers = client._headers_job(
            self.URL, {"user-agent": "RequestUA/2.0", "REFERER": "https://a.example/"}, True, False
        )
        names = [k.lower() for k in headers]
        assert names.count("user-agent") == 1
        assert names.count("accept-language") == 1
        assert names.count("referer") == 1
        assert headers["user-agent"] == "RequestUA/2.0"
        assert headers["Accept-Language"] == "fr"
        assert headers["REFERER"] == "https://a.example/"

    @pytest.mark.parametrize("impersonate_enabled", [True, False])
    def test_stealth_does_not_add_google_referer(self, impersonate_enabled):
        headers = FetcherClient()._headers_job(self.URL, {}, True, impersonate_enabled)
        assert all(k.lower() != "referer" for k in headers)
        if not impersonate_enabled:
            assert any(k.lower() == "user-agent" for k in headers)


class TestMergeRequestArgsSkipsBrowserParams:
    """Verify that browser-only keyword arguments are stripped before
    the request dict is forwarded to curl_cffi's Session.request()."""

    def _build_args(self, **extra_kwargs):
        """Helper: instantiate a FetcherClient and call _merge_request_args."""
        client = FetcherClient()
        return client._merge_request_args(url="https://example.com", **extra_kwargs)

    def test_block_ads_excluded(self):
        """block_ads is a browser-engine param and must not leak into the
        HTTP request dict (fixes #247)."""
        args = self._build_args(block_ads=True)
        assert "block_ads" not in args

    def test_google_search_excluded(self):
        """google_search is a browser-engine param and should be stripped."""
        args = self._build_args(google_search=True)
        assert "google_search" not in args

    def test_extra_headers_excluded(self):
        """extra_headers is a browser-engine param and should be stripped."""
        args = self._build_args(extra_headers={"X-Custom": "val"})
        assert "extra_headers" not in args

    def test_url_present(self):
        """The url must always be present in the output dict."""
        args = self._build_args()
        assert args["url"] == "https://example.com"

    def test_valid_kwargs_passed_through(self):
        """Arbitrary curl_cffi-compatible kwargs should survive."""
        args = self._build_args(cookies={"session": "abc"})
        assert args.get("cookies") == {"session": "abc"}


class TestMergeRequestArgsEncodesDataAndParams:
    """Verify repeated form values and preserve existing query values."""

    def _build_args(self, **extra_kwargs):
        client = FetcherClient()
        return client._merge_request_args(url="https://example.com", **extra_kwargs)

    def test_data_list_becomes_repeated_keys(self):
        args = self._build_args(data={"tags": ["a", "b"]})
        assert args["data"] == "tags=a&tags=b"

    def test_data_int_list_becomes_repeated_keys(self):
        args = self._build_args(data={"ids": [1, 2]})
        assert args["data"] == "ids=1&ids=2"

    def test_data_tuple_and_set_values_are_expanded(self):
        args = self._build_args(data={"t": ("a", "b"), "s": {"x"}})
        assert args["data"] == "t=a&t=b&s=x"

    def test_data_none_value_is_preserved(self):
        args = self._build_args(data={"opt": None, "q": "x"})
        assert args["data"] == "opt=None&q=x"

    def test_data_scalars_are_unchanged(self):
        args = self._build_args(data={"a": "1", "b": 2, "c": "x y"})
        assert args["data"] == "a=1&b=2&c=x+y"

    def test_data_dict_keeps_form_content_type(self):
        args = self._build_args(data={"tags": ["a", "b"]})
        assert args["headers"]["Content-Type"] == "application/x-www-form-urlencoded"

    def test_data_dict_keeps_caller_content_type(self):
        args = self._build_args(data={"a": "1"}, headers={"content-type": "text/plain"})
        assert args["headers"]["content-type"] == "text/plain"
        assert "Content-Type" not in args["headers"]

    def test_params_none_value_is_preserved(self):
        args = self._build_args(params={"page": None, "q": "x"})
        assert args["params"] == {"page": None, "q": "x"}

    def test_params_list_is_unchanged(self):
        args = self._build_args(params={"tag": ["a", "b"]})
        assert args["params"] == {"tag": ["a", "b"]}

    def test_non_dict_data_is_untouched(self):
        pairs = [("tags", ["a", "b"]), ("opt", None)]
        assert self._build_args(data="a=1&b=2")["data"] == "a=1&b=2"
        assert self._build_args(data=b"raw")["data"] == b"raw"
        assert self._build_args(data=pairs)["data"] is pairs
        assert "Content-Type" not in self._build_args(data="a=1")["headers"]

    def test_non_dict_params_is_untouched(self):
        pairs = [("page", None), ("q", "x")]
        assert self._build_args(params=pairs)["params"] is pairs

    def test_dict_data_with_multipart_is_rejected(self):
        with pytest.raises(TypeError, match="bytes"):
            self._build_args(data={"a": "1"}, multipart=object())


@pytest.mark.asyncio
async def test_http_clients_reject_unprepared_bodies(tmp_path):
    received = []

    def receive(environ, start_response):
        received.append(environ["wsgi.input"].read(int(environ["CONTENT_LENGTH"] or 0)))
        start_response("200 OK", [("Content-Type", "text/plain")])
        return [b"ok"]

    async def chunks():
        yield b"async"

    async def post(client, **kwargs):
        response = client.post(server.url, retries=1, **kwargs)
        return await response if isawaitable(response) else response

    path = tmp_path / "upload.bin"
    path.write_bytes(b"file")
    async_chunks = chunks()
    with Server(application=receive) as server, ExitStack() as resources, FetcherSession() as sync:
        stream = resources.enter_context(BytesIO(b"alpha"))
        file = resources.enter_context(path.open("rb"))
        curl = resources.enter_context(closing(Curl()))
        mime = resources.enter_context(closing(CurlMime(curl)))
        mime.addpart(name="file", data=b"alpha")
        iterator = iter([b"chunk"])
        invalid: list[dict[str, Any]] = [
            {field: value} for field in ("data", "content") for value in (stream, file, iterator, async_chunks)
        ] + [
            {"data": stream, "content": b"raw"},
            {"content": stream, "json": False},
            {"multipart": mime},
            {"files": {}},
        ]
        async with FetcherSession() as async_session:
            clients = (Fetcher, AsyncFetcher, sync, async_session)
            for options in invalid:
                with pytest.raises(TypeError, match="bytes"):
                    Request(server.url, method="POST", **options)
                for client in clients:
                    with pytest.raises(TypeError, match="bytes"):
                        await post(client, **options)
            assert received == []
            assert stream.tell() == file.tell() == 0
            assert next(iterator) == b"chunk"
            assert await anext(async_chunks) == b"async"
            await async_chunks.aclose()
            valid: list[tuple[dict[str, Any], bytes]] = [
                ({"data": {"tag": ["a", "b"]}}, b"tag=a&tag=b"),
                ({"data": "ignored", "json": False}, b"false"),
                ({"content": bytearray(b"raw"), "files": None, "multipart": None}, b"raw"),
            ]
            for client in clients:
                for options, expected in valid:
                    assert (await post(client, **options)).body == b"ok"
                    assert received[-1] == expected

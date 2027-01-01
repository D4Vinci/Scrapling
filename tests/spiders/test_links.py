"""Tests for `LinkExtractor`."""

import re

import pytest

from scrapling.engines.toolbelt.custom import Response
from scrapling.spiders.links import IGNORED_EXTENSIONS, LinkExtractor


def _make_response(html: str | bytes, url: str = "https://example.com/page", encoding: str = "utf-8") -> Response:
    """Build a minimal Response wrapping the given HTML."""
    return Response(
        url=url,
        content=html,
        status=200,
        reason="OK",
        cookies={},
        headers={},
        request_headers={},
        encoding=encoding,
    )


HTML_BASIC = """
<html><body>
  <a href="/posts/1">post 1</a>
  <a href="/posts/2">post 2</a>
  <a href="https://other.com/page">external</a>
  <a href="/about">about</a>
  <a href="mailto:x@example.com">mail</a>
  <a href="javascript:alert(1)">js</a>
  <a href="/file.pdf">pdf</a>
  <area href="/area-link">area</area>
  <link rel="stylesheet" href="/style.css">
</body></html>
"""


class TestExtractBasic:
    def test_default_extracts_a_and_area_with_href(self):
        resp = _make_response(HTML_BASIC)
        urls = LinkExtractor().extract(resp)
        # mailto/javascript filtered (non-http scheme), .pdf filtered (deny_extensions)
        # link[rel=stylesheet] not in default tags
        assert "https://example.com/posts/1" in urls
        assert "https://example.com/posts/2" in urls
        assert "https://example.com/about" in urls
        assert "https://example.com/area-link" in urls
        assert "https://other.com/page" in urls
        assert all(not u.startswith("mailto:") for u in urls)
        assert all(not u.startswith("javascript:") for u in urls)
        assert not any(u.endswith(".pdf") for u in urls)
        assert not any(u.endswith(".css") for u in urls)

    def test_relative_urls_become_absolute_via_urljoin(self):
        resp = _make_response('<a href="foo/bar">x</a>', url="https://example.com/sub/")
        assert LinkExtractor().extract(resp) == ["https://example.com/sub/foo/bar"]


class TestMalformedLinks:
    @pytest.mark.parametrize("canonicalize", [True, False])
    @pytest.mark.parametrize("deny_extensions", [None, ()])
    @pytest.mark.parametrize(
        "url",
        [
            "https://[broken/page",
            "https://broken]/page",
            "https://example.com\uff0fother/",
            "https://example.com:99999/page",
            "https://example.com:badport/page",
        ],
    )
    def test_matches_rejects_bad_urls(
        self, url: str, canonicalize: bool, deny_extensions: tuple | None, caplog: pytest.LogCaptureFixture
    ) -> None:
        """URL matching returns False and logs a debug message when URL parsing fails."""
        with caplog.at_level("DEBUG", logger="scrapling"):
            assert LinkExtractor(canonicalize=canonicalize, deny_extensions=deny_extensions).matches(url) is False
        assert f"Skipping the extraction of bad URL {url!r}" in caplog.text

    def test_matches_rejects_empty_hostname(self) -> None:
        assert LinkExtractor(canonicalize=False).matches("https:///only-path") is False
        assert LinkExtractor(canonicalize=False).matches("https://") is False

    @pytest.mark.parametrize("canonicalize", [True, False])
    @pytest.mark.parametrize(
        "href",
        [
            "http://[broken",
            "//[not-an-ip]/",
            "https://example.com\uff0fother/",
            "https://example.com:99999/page",
        ],
    )
    def test_bad_href_does_not_discard_valid_links(self, href: str, canonicalize: bool) -> None:
        """A bad link must not prevent either neighboring link from being returned."""
        response = _make_response(f'<a href="/before">before</a><a href="{href}">bad</a><a href="/after">after</a>')
        assert LinkExtractor(canonicalize=canonicalize).extract(response) == [
            "https://example.com/before",
            "https://example.com/after",
        ]

    @pytest.mark.parametrize("canonicalize", [True, False])
    def test_bad_url_returned_by_process_is_skipped(self, canonicalize: bool) -> None:
        """URL normalization also handles malformed output from a process callback."""

        def process(url: str) -> str:
            """Rewrite one URL to a malformed bracketed host."""
            return "http://[broken" if url.endswith("/bad") else url

        response = _make_response('<a href="/bad">bad</a><a href="/after">after</a>')
        assert LinkExtractor(process=process, canonicalize=canonicalize).extract(response) == [
            "https://example.com/after"
        ]

    def test_process_errors_still_propagate(self) -> None:
        """Exceptions raised by user code must not be mistaken for malformed URLs."""

        def process(url: str) -> str:
            """Fail to process an otherwise valid URL."""
            raise ValueError("process callback failed")

        with pytest.raises(ValueError, match="process callback failed"):
            LinkExtractor(process=process).extract(_make_response('<a href="/valid">valid</a>'))

    def test_valid_ipv6_link_is_kept(self) -> None:
        """Bracketed IPv6 hosts are valid when their address is well formed."""
        response = _make_response('<a href="http://[::1]/page">IPv6</a>')
        assert LinkExtractor().extract(response) == ["http://[::1]/page"]


class TestAllowDeny:
    def test_allow_regex_filters_in(self):
        resp = _make_response(HTML_BASIC)
        urls = LinkExtractor(allow=r"/posts/").extract(resp)
        assert urls == ["https://example.com/posts/1", "https://example.com/posts/2"]

    def test_deny_regex_filters_out(self):
        resp = _make_response(HTML_BASIC)
        urls = LinkExtractor(deny=r"/posts/").extract(resp)
        assert "https://example.com/posts/1" not in urls
        assert "https://example.com/about" in urls

    def test_deny_overrides_allow(self):
        resp = _make_response(HTML_BASIC)
        urls = LinkExtractor(allow=r"/posts/", deny=r"/posts/2").extract(resp)
        assert urls == ["https://example.com/posts/1"]

    def test_compiled_pattern_accepted(self):
        resp = _make_response(HTML_BASIC)
        pat = re.compile(r"/posts/\d+$")
        urls = LinkExtractor(allow=pat).extract(resp)
        assert len(urls) == 2

    def test_iterable_of_patterns(self):
        resp = _make_response(HTML_BASIC)
        urls = LinkExtractor(allow=[r"/posts/", r"/about"]).extract(resp)
        assert "https://example.com/posts/1" in urls
        assert "https://example.com/about" in urls


class TestDomains:
    def test_allow_domains_keeps_only_matching(self):
        resp = _make_response(HTML_BASIC)
        urls = LinkExtractor(allow_domains="example.com").extract(resp)
        assert all("example.com" in u for u in urls)
        assert "https://other.com/page" not in urls

    def test_allow_domains_matches_subdomains(self):
        html = '<a href="https://api.example.com/x">a</a><a href="https://other.com/y">b</a>'
        resp = _make_response(html)
        urls = LinkExtractor(allow_domains="example.com").extract(resp)
        assert urls == ["https://api.example.com/x"]

    def test_deny_domains_filters_out(self):
        resp = _make_response(HTML_BASIC)
        urls = LinkExtractor(deny_domains="other.com").extract(resp)
        assert "https://other.com/page" not in urls
        assert "https://example.com/posts/1" in urls


class TestRestrict:
    def test_restrict_css_scopes_extraction(self):
        html = """
        <html><body>
            <nav><a href="/nav-link">n</a></nav>
            <main><a href="/main-link">m</a></main>
        </body></html>
        """
        resp = _make_response(html)
        urls = LinkExtractor(restrict_css="main").extract(resp)
        assert urls == ["https://example.com/main-link"]

    def test_restrict_xpath_scopes_extraction(self):
        html = """
        <html><body>
            <div id="header"><a href="/h">h</a></div>
            <div id="content"><a href="/c">c</a></div>
        </body></html>
        """
        resp = _make_response(html)
        urls = LinkExtractor(restrict_xpath='//div[@id="content"]').extract(resp)
        assert urls == ["https://example.com/c"]

    def test_restrict_css_matching_the_link_itself(self):
        html = """
        <html><body>
            <div id="nav"><a class="next" href="/next">next</a></div>
            <a class="other" href="/other">other</a>
        </body></html>
        """
        resp = _make_response(html)
        assert LinkExtractor(restrict_css="a.next").extract(resp) == ["https://example.com/next"]

    def test_restrict_xpath_matching_the_link_itself(self):
        html = """
        <html><body>
            <div id="nav"><a class="next" href="/next">next</a></div>
            <a class="other" href="/other">other</a>
        </body></html>
        """
        resp = _make_response(html)
        assert LinkExtractor(restrict_xpath='//a[@class="next"]').extract(resp) == ["https://example.com/next"]

    def test_restrict_container_and_link_keep_order_without_duplicates(self):
        html = """
        <html><body>
            <div id="nav"><a href="/first">first</a><a class="next" href="/next">next</a></div>
            <a href="/outer"><area href="/inner"></a>
        </body></html>
        """
        resp = _make_response(html)
        assert LinkExtractor(restrict_css="#nav").extract(resp) == [
            "https://example.com/first",
            "https://example.com/next",
        ]
        # The matched <a> still contributes its own link, then the links inside it
        assert LinkExtractor(restrict_css="a[href='/outer']").extract(resp) == [
            "https://example.com/outer",
            "https://example.com/inner",
        ]
        # A container and the links inside it are both matched, but each link is returned once
        assert LinkExtractor(restrict_css="#nav, #nav a").extract(resp) == [
            "https://example.com/first",
            "https://example.com/next",
        ]

    def test_restrict_matching_nothing_extracts_nothing(self):
        html = """
        <html><body>
            <nav><a href="/nav-link">n</a></nav>
            <main><a href="/main-link">m</a></main>
        </body></html>
        """
        resp = _make_response(html)
        assert LinkExtractor(restrict_css=".pagination").extract(resp) == []
        assert LinkExtractor(restrict_xpath='//div[@class="pagination"]').extract(resp) == []
        assert LinkExtractor(restrict_css=".pagination", restrict_xpath="//aside").extract(resp) == []


class TestTagsAttrs:
    def test_custom_tags_and_attrs_for_stylesheets(self):
        html = '<link rel="stylesheet" href="/style.css"><a href="/page">p</a>'
        resp = _make_response(html)
        # Override deny_extensions to allow .css through, and pick up <link href>
        urls = LinkExtractor(tags=("link",), attrs=("href",), deny_extensions=()).extract(resp)
        assert urls == ["https://example.com/style.css"]


class TestCanonicalization:
    def test_query_params_sorted(self):
        resp = _make_response('<a href="/x?b=2&a=1">x</a>')
        urls = LinkExtractor().extract(resp)
        assert urls == ["https://example.com/x?a=1&b=2"]

    def test_fragment_dropped_by_default(self):
        resp = _make_response('<a href="/x#section">x</a>')
        urls = LinkExtractor().extract(resp)
        assert urls == ["https://example.com/x"]

    def test_keep_fragment_preserves_it(self):
        resp = _make_response('<a href="/x#section">x</a>')
        urls = LinkExtractor(keep_fragment=True).extract(resp)
        assert urls == ["https://example.com/x#section"]

    def test_canonicalize_off_leaves_url_unchanged(self):
        resp = _make_response('<a href="/x?b=2&a=1#f">x</a>')
        urls = LinkExtractor(canonicalize=False).extract(resp)
        assert urls == ["https://example.com/x?b=2&a=1#f"]

    @pytest.mark.parametrize("canonicalize", [True, False])
    def test_query_uses_the_page_encoding(self, canonicalize: bool) -> None:
        html = '<html><body><a href="/手机?q=手机#手机">x</a><a href="/s?q=&#54620;">y</a></body></html>'
        response = _make_response(html.encode("gb2312"), encoding="gb2312")

        links = LinkExtractor(canonicalize=canonicalize, keep_fragment=True).extract(response)

        path = "%E6%89%8B%E6%9C%BA"
        assert links[0] == f"https://example.com/{path}?q=%CA%D6%BB%FA#{path}"
        assert len(links) == 2, "a character missing from the page's charset must not drop the link"

    @pytest.mark.parametrize("canonicalize", [True, False])
    def test_query_of_processed_url_uses_the_page_encoding(self, canonicalize: bool) -> None:
        response = _make_response("<a href=\"javascript:go('手机')\">x</a>".encode("gbk"), encoding="gbk")

        def process(url: str) -> str:
            return "https://example.com/s?q=" + url.split("'")[1]

        links = LinkExtractor(canonicalize=canonicalize, process=process).extract(response)

        assert links == ["https://example.com/s?q=%CA%D6%BB%FA"]


class TestDedup:
    def test_unique_drops_duplicates(self):
        html = '<a href="/x">a</a><a href="/x">b</a><a href="/x?">c</a>'
        resp = _make_response(html)
        urls = LinkExtractor().extract(resp)
        # canonicalize collapses /x and /x? together
        assert urls == ["https://example.com/x"]


class TestExtensions:
    def test_default_deny_extensions_drops_pdf_zip_images(self):
        html = '<a href="/a.pdf">pdf</a><a href="/b.zip">zip</a><a href="/c.png">png</a><a href="/d">ok</a>'
        resp = _make_response(html)
        urls = LinkExtractor().extract(resp)
        assert urls == ["https://example.com/d"]

    def test_default_deny_extensions_drops_compound_archive(self):
        html = '<a href="/dataset.tar.gz">archive</a><a href="/d">ok</a>'
        resp = _make_response(html)
        urls = LinkExtractor().extract(resp)
        assert urls == ["https://example.com/d"]

    def test_custom_deny_extensions_overrides_default(self):
        html = '<a href="/a.pdf">pdf</a><a href="/b.zip">zip</a>'
        resp = _make_response(html)
        urls = LinkExtractor(deny_extensions={"zip"}).extract(resp)
        # .pdf now allowed because we replaced the set
        assert urls == ["https://example.com/a.pdf"]

    def test_custom_deny_extensions_honors_compound_extension(self):
        ex = LinkExtractor(deny_extensions={"tar.gz"})
        assert ex.matches("https://example.com/dataset.tar.gz") is False
        assert ex.matches("https://example.com/dataset.gz") is True

    def test_empty_deny_extensions_allows_everything(self):
        html = '<a href="/a.pdf">pdf</a>'
        resp = _make_response(html)
        urls = LinkExtractor(deny_extensions=()).extract(resp)
        assert urls == ["https://example.com/a.pdf"]


class TestStrip:
    def test_strip_removes_whitespace(self):
        resp = _make_response('<a href="  /spaced  ">x</a>')
        urls = LinkExtractor().extract(resp)
        assert urls == ["https://example.com/spaced"]


class TestMatches:
    def test_matches_honors_allow(self):
        ex = LinkExtractor(allow=r"/posts/")
        assert ex.matches("https://example.com/posts/1") is True
        assert ex.matches("https://example.com/about") is False

    def test_matches_honors_deny(self):
        ex = LinkExtractor(deny=r"/admin")
        assert ex.matches("https://example.com/admin/x") is False
        assert ex.matches("https://example.com/posts/1") is True

    def test_matches_honors_allow_domains(self):
        ex = LinkExtractor(allow_domains="example.com")
        assert ex.matches("https://api.example.com/x") is True
        assert ex.matches("https://other.com/x") is False

    def test_matches_honors_deny_extensions(self):
        ex = LinkExtractor()
        assert ex.matches("https://example.com/file.pdf") is False
        assert ex.matches("https://example.com/page") is True

    def test_matches_rejects_non_http_schemes(self):
        ex = LinkExtractor()
        assert ex.matches("mailto:x@example.com") is False
        assert ex.matches("javascript:void(0)") is False
        assert ex.matches("ftp://example.com/x") is False

    def test_matches_canonicalizes_before_checking(self):
        ex = LinkExtractor(allow=r"a=1&b=2$")
        # the URL has params in the wrong order; canonicalize sorts them
        assert ex.matches("https://example.com/x?b=2&a=1") is True


class TestIgnoredExtensions:
    def test_constant_includes_common_binary_types(self):
        for ext in ("pdf", "zip", "png", "mp4", "exe"):
            assert ext in IGNORED_EXTENSIONS

"""Regression tests for robots.txt URL detection in `SitemapSpider`."""

import pytest

from scrapling.engines.toolbelt.custom import Response
from scrapling.spiders.request import Request
from scrapling.spiders.templates.sitemap import SitemapSpider


ROBOTS_BODY = b"User-agent: *\nSitemap: https://example.com/sitemap.xml\n"
URLSET_XML = (
    b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    b"<url><loc>https://example.com/page</loc></url></urlset>"
)


def _make_response(body: bytes, url: str) -> Response:
    resp = Response(
        url=url,
        content=body,
        status=200,
        reason="OK",
        cookies={},
        headers={},
        request_headers={},
    )
    resp.request = Request(url, sid="default")
    return resp


async def _collect(agen) -> list:
    return [item async for item in agen]


class _S(SitemapSpider):
    name = "s"

    def rules(self):
        return []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/robots.txt",
        "https://example.com/robots.txt/",
        "https://example.com/robots.txt//",
        "https://example.com/robots.txt?cache=1",
        "https://example.com:8080/robots.txt/",
    ],
)
async def test_robots_url_with_optional_trailing_slash_yields_sitemap_requests(url: str) -> None:
    spider = _S()
    out = await _collect(spider._parse_sitemap(_make_response(ROBOTS_BODY, url)))
    assert [req.url for req in out] == ["https://example.com/sitemap.xml"]
    assert out[0].callback == spider._parse_sitemap


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/sitemap.xml",
        "https://example.com/not-robots.txt",
        "https://example.com/robots.txt.bak",
        "https://example.com/robots.txt/extra",
        "https://example.com/robots.txt/extra/",
    ],
)
async def test_robots_lookalike_urls_are_still_parsed_as_sitemaps(url: str) -> None:
    spider = _S()
    out = await _collect(spider._parse_sitemap(_make_response(URLSET_XML, url)))
    assert [req.url for req in out] == ["https://example.com/page"]

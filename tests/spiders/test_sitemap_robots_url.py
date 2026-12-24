"""Regression tests for robots.txt URL detection in `SitemapSpider`."""

import pytest

from scrapling.core._types import AsyncGenerator
from scrapling.engines.toolbelt.custom import Response
from scrapling.spiders.request import Request
from scrapling.spiders.templates.sitemap import SitemapSpider


ROBOTS_BODY = b"User-agent: *\nSitemap: https://example.com/sitemap.xml\n"
URLSET_XML = (
    b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    b"<url><loc>https://example.com/page</loc></url></urlset>"
)


def _make_response(body: bytes, url: str) -> Response:
    """Build a minimal Response with a request attached, as the spider expects."""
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


async def _collect(agen: AsyncGenerator) -> list:
    """Consume an async generator into a list."""
    return [item async for item in agen]


class _S(SitemapSpider):
    """Minimal spider with no dispatch rules."""

    name = "s"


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
    """Robots.txt URLs with a trailing slash still yield their Sitemap directives."""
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
    """Paths that only look like robots.txt keep using the XML sitemap parser."""
    spider = _S()
    out = await _collect(spider._parse_sitemap(_make_response(URLSET_XML, url)))
    assert [req.url for req in out] == ["https://example.com/page"]

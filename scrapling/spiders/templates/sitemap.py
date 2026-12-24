"""Sitemap template spider."""

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from lxml import etree
from protego import Protego

from scrapling.core._types import (
    TYPE_CHECKING,
    Any,
    AsyncGenerator,
    Dict,
    List,
    Optional,
    Union,
)
from scrapling.spiders.links import LinkExtractor
from scrapling.spiders.request import Request
from scrapling.spiders.spider import Spider
from scrapling.spiders.templates.crawler import CrawlRule
from scrapling.spiders.templates._utils import _decompress

if TYPE_CHECKING:
    from scrapling.engines.toolbelt.custom import Response


__all__ = ["SitemapSpider"]

# A CDATA section (group 1, kept as is since its content is literal), or a `&` that doesn't start an entity or
# character reference, like the raw query strings many sitemaps carry
_BARE_AMPERSAND = re.compile(rb"(<!\[CDATA\[.*?\]\]>)|&(?!(?:[A-Za-z][\w.-]*|#[0-9]+|#x[0-9A-Fa-f]+);)", re.DOTALL)


def _escape_bare_ampersands(body: bytes) -> bytes:
    """Escape every bare `&` in an ASCII-compatible XML body, leaving CDATA sections untouched."""
    return _BARE_AMPERSAND.sub(lambda m: m[1] or b"&amp;", body)


@dataclass
class SitemapResult:
    """Parsed sitemap body.

    `urls` holds the entries from a `<urlset>`; `sitemaps` holds child sitemap
    URLs from a `<sitemapindex>` (each of which is fetched recursively).
    """

    urls: List[str] = field(default_factory=list)
    sitemaps: List[str] = field(default_factory=list)


class SitemapSpider(Spider):
    """A Spider that seeds a crawl from sitemap(s), and follows the rules.

    Override `rules()` to return a list of `CrawlRule`s.

    If there are no rules provided, all non-sitemap urls will be redirected to `parse()`, which must be overridden or it will raise `NotImplementedError`.

    :cvar sitemap_urls: Explicit list of sitemap (or robots.txt) URLs to fetch.
    :cvar sitemap_follow: `LinkExtractor` filtering which child sitemaps inside a
        `<sitemapindex>` to descend into. ``None`` means descend into all.
    :cvar sitemap_alternate_links: When enabled, alternate-language URLs are also
        routed through `rules()`.
    """

    sitemap_urls: List[str] = []
    sitemap_follow: Optional[LinkExtractor] = None
    sitemap_alternate_links: bool = False

    def rules(self) -> List[CrawlRule]:
        """Override to define dispatch rules for sitemap URLs."""
        return []

    async def start_requests(self) -> AsyncGenerator[Request, None]:
        if self.sitemap_urls:
            for url in self.sitemap_urls:
                yield Request(url, callback=self._parse_sitemap)
            return

        raise RuntimeError("`SitemapSpider` needs `sitemap_urls` to be set.")

    async def parse(self, response: "Response") -> AsyncGenerator[Union[Dict[str, Any], Request, None], None]:
        """Default callback for processing responses"""
        raise NotImplementedError(f"{self.__class__.__name__} must implement parse() method")
        yield  # Make this a generator for type checkers

    def _robots_body(self, response: "Response") -> List[str]:
        """Extract `Sitemap` directives from a robots.txt body via protego."""
        try:
            text = response.body.decode(response.encoding, errors="replace")
            # Left in place, a BOM hides the first directive from protego
            parser = Protego.parse(text.removeprefix("\N{BYTE ORDER MARK}"))
        except Exception as e:
            self.logger.warning(f"Failed to parse robots.txt: {e}")
            return []
        return list(parser.sitemaps)

    def _extract_urls(self, root: Any) -> List[str]:
        urls: List[str] = []
        for url_el in root:
            if self._get_type(url_el) != "url":
                continue

            for child in url_el:
                name = self._get_type(child)
                if name == "loc" and child.text:
                    urls.append(child.text.strip())
                elif self.sitemap_alternate_links and name == "link":
                    href = child.get("href")
                    if href:
                        urls.append(href.strip())
        return urls

    @staticmethod
    def _get_type(el: Any) -> str:
        if not isinstance(el.tag, str):
            return ""
        return etree.QName(el.tag).localname

    def _sm_body(self, body: bytes, content_type: Optional[str] = None) -> SitemapResult:
        """Parse a sitemap body and return its URLs and any child sitemaps."""
        try:
            body = _decompress(body, content_type)
        except OSError as e:
            self.logger.warning(f"Failed to decompress sitemap: {e}")
            return SitemapResult()

        try:
            root = etree.fromstring(body)
        except etree.XMLSyntaxError as e:
            # Retry once without a bare `&` or whitespace before the XML declaration, which would otherwise drop
            # the whole sitemap. The fixes work on bytes, so skip UTF-16/32 bodies (a NUL in the first 4 bytes).
            # Not `recover=True`: after its first error, libxml2 drops every later `&amp;`, corrupting URLs.
            if b"\x00" in body[:4]:
                self.logger.warning(f"Failed to parse sitemap XML: {e}")
                return SitemapResult()
            try:
                root = etree.fromstring(_escape_bare_ampersands(body.lstrip()))
            except etree.XMLSyntaxError as e:
                self.logger.warning(f"Failed to parse sitemap XML: {e}")
                return SitemapResult()

        root_name = self._get_type(root)
        if root_name == "sitemapindex":
            locs = []
            for sm_el in root:
                if self._get_type(sm_el) == "sitemap":
                    for child in sm_el:
                        if self._get_type(child) == "loc" and child.text:
                            locs.append(child.text.strip())
                            break
            return SitemapResult(sitemaps=locs)
        if root_name == "urlset":
            return SitemapResult(urls=self._extract_urls(root))

        self.logger.warning(f"Unknown sitemap root element: {root_name!r}")
        return SitemapResult()

    def _safe_follow(self, response: "Response", url: str, callback: Any) -> Optional[Request]:
        try:
            req = response.follow(url, callback=callback)
            _ = urlsplit(req.url).port
            return req
        except ValueError:
            self.logger.debug(f"Skipping bad sitemap URL {url!r}")
            return None

    @staticmethod
    def _is_robots_txt_url(url: str) -> bool:
        """Return True when `url` points at a robots.txt file, with or without trailing slashes."""
        return urlsplit(url).path.rstrip("/").endswith("/robots.txt")

    async def _parse_sitemap(self, response: "Response") -> AsyncGenerator[Union[Dict[str, Any], Request, None], None]:
        if self._is_robots_txt_url(response.url):
            sitemaps = self._robots_body(response)
            if not sitemaps:
                self.logger.warning(f"No Sitemaps found in {response.url}")

            for sitemap_url in sitemaps:
                if (req := self._safe_follow(response, sitemap_url, self._parse_sitemap)) is not None:
                    yield req
            return

        content_type = response.headers.get("content-type") if response.headers else None
        result = self._sm_body(response.body, content_type=content_type)

        # Descend into child sitemaps (apply sitemap_follow filter if present)
        for child_url in result.sitemaps:
            if self.sitemap_follow is not None and not self.sitemap_follow.matches(child_url):
                continue
            if (req := self._safe_follow(response, child_url, self._parse_sitemap)) is not None:
                yield req

        # Dispatch each URL through rules() (first match wins; unmatched drop unless rules empty)
        rules = self.rules()
        for url in result.urls:
            req = self._dispatch(response, url, rules)
            if req is not None:
                yield req

    def _dispatch(self, response: "Response", url: str, rules: List[CrawlRule]) -> Optional[Request]:
        # The callback is always set explicitly, otherwise `follow()` would inherit `_parse_sitemap` from the sitemap request
        if not rules:
            return self._safe_follow(response, url, self.parse)
        for rule in rules:
            if rule.link_extractor.matches(url):
                req = self._safe_follow(response, url, rule.callback or self.parse)
                if req is None:
                    return None
                if rule.priority is not None:
                    req.priority = rule.priority
                if rule.process_request is not None:
                    req = rule.process_request(req, response)
                return req
        return None

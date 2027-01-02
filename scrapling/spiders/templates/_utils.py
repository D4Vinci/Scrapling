"""Shared helpers for template spiders."""

import re
from gzip import BadGzipFile, GzipFile
from io import BytesIO
from zlib import error as ZlibError

from lxml import etree
from lxml.etree import _Element

from scrapling.core._types import Optional

__all__ = ["_decompress", "_parse_xml"]

_GZIP_MAGIC = b"\x1f\x8b"
_GUNZIP_MAX_SIZE = 64 * 1024 * 1024  # 64 MiB cap, defends against gzip bombs

# A CDATA section (group 1, kept as is since its content is literal), or a `&` that doesn't start an entity or
# character reference, like the raw query strings many sitemaps and feeds carry
_BARE_AMPERSAND = re.compile(rb"(<!\[CDATA\[.*?\]\]>)|&(?!(?:[A-Za-z][\w.-]*|#[0-9]+|#x[0-9A-Fa-f]+);)", re.DOTALL)


def _decompress(body: bytes, content_type: Optional[str]) -> bytes:
    """Gunzip `body` when its magic bytes say it's gzipped, capped against gzip bombs.

    The content-type isn't trusted: servers label plain XML as `application/x-gzip`, and the HTTP client already
    undoes `Content-Encoding: gzip`, so only the bytes tell whether there is anything left to gunzip.
    """
    if body[:2] == _GZIP_MAGIC:
        out = bytearray()
        try:
            with GzipFile(fileobj=BytesIO(body)) as f:
                while chunk := f.read1(8192):
                    out.extend(chunk)
                    if len(out) > _GUNZIP_MAX_SIZE:
                        raise OSError(f"gzip output exceeds {_GUNZIP_MAX_SIZE} bytes")
        except (EOFError, ZlibError) as e:
            raise BadGzipFile(str(e)) from e
        return bytes(out)
    return body


def _escape_bare_ampersands(body: bytes) -> bytes:
    """Escape every bare `&` in an ASCII-compatible XML body, leaving CDATA sections untouched."""
    return _BARE_AMPERSAND.sub(lambda m: m[1] or b"&amp;", body)


def _parse_xml(body: bytes) -> _Element:
    """Parse an XML body, tolerating a bare `&` or whitespace before the XML declaration.

    :raises etree.XMLSyntaxError: When the body still can't be parsed without them.
    """
    try:
        return etree.fromstring(body)
    except etree.XMLSyntaxError:
        # Retry once without a bare `&` or whitespace before the XML declaration, which would otherwise drop
        # the whole document. The fixes work on bytes, so skip UTF-16/32 bodies (a NUL in the first 4 bytes).
        # Not `recover=True`: after its first error, libxml2 drops every later `&amp;`, corrupting URLs.
        if b"\x00" in body[:4]:
            raise
    return etree.fromstring(_escape_bare_ampersands(body.lstrip()))

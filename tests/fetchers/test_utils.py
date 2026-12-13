from unittest.mock import Mock

import pytest

from scrapling.engines.toolbelt.convertor import ResponseFactory
from scrapling.engines.toolbelt.custom import StatusText, Response
from scrapling.engines.toolbelt.navigation import construct_proxy_dict
from browserforge.headers.generator import SUPPORTED_OPERATING_SYSTEMS

from scrapling.engines.toolbelt import fingerprints
from scrapling.engines.toolbelt.fingerprints import (
    get_os_name,
    generate_headers,
    driven_browser_version,
)


@pytest.fixture
def status_map():
    return {
        100: "Continue",
        101: "Switching Protocols",
        102: "Processing",
        103: "Early Hints",
        200: "OK",
        201: "Created",
        202: "Accepted",
        203: "Non-Authoritative Information",
        204: "No Content",
        205: "Reset Content",
        206: "Partial Content",
        207: "Multi-Status",
        208: "Already Reported",
        226: "IM Used",
        300: "Multiple Choices",
        301: "Moved Permanently",
        302: "Found",
        303: "See Other",
        304: "Not Modified",
        305: "Use Proxy",
        307: "Temporary Redirect",
        308: "Permanent Redirect",
        400: "Bad Request",
        401: "Unauthorized",
        402: "Payment Required",
        403: "Forbidden",
        404: "Not Found",
        405: "Method Not Allowed",
        406: "Not Acceptable",
        407: "Proxy Authentication Required",
        408: "Request Timeout",
        409: "Conflict",
        410: "Gone",
        411: "Length Required",
        412: "Precondition Failed",
        413: "Payload Too Large",
        414: "URI Too Long",
        415: "Unsupported Media Type",
        416: "Range Not Satisfiable",
        417: "Expectation Failed",
        418: "I'm a teapot",
        421: "Misdirected Request",
        422: "Unprocessable Entity",
        423: "Locked",
        424: "Failed Dependency",
        425: "Too Early",
        426: "Upgrade Required",
        428: "Precondition Required",
        429: "Too Many Requests",
        431: "Request Header Fields Too Large",
        451: "Unavailable For Legal Reasons",
        500: "Internal Server Error",
        501: "Not Implemented",
        502: "Bad Gateway",
        503: "Service Unavailable",
        504: "Gateway Timeout",
        505: "HTTP Version Not Supported",
        506: "Variant Also Negotiates",
        507: "Insufficient Storage",
        508: "Loop Detected",
        510: "Not Extended",
        511: "Network Authentication Required",
    }


def test_parsing_response_status(status_map):
    """Test if using different http responses' status codes returns the expected result"""
    for status_code, expected_status_text in status_map.items():
        assert StatusText.get(status_code) == expected_status_text


def test_unknown_status_code():
    """Test handling of an unknown status code"""
    assert StatusText.get(1000) == "Unknown Status Code"


def test_browser_encoding_unquoted_charset():
    """A charset declared without quotes is returned verbatim."""
    assert ResponseFactory._extract_encoding("text/html; charset=utf-8") == "utf-8"
    assert ResponseFactory._extract_encoding("text/html; charset=ISO-8859-1") == "ISO-8859-1"
    assert ResponseFactory._extract_encoding("text/html;charset=windows-1252") == "windows-1252"


def test_browser_encoding_quoted_charset():
    """A quoted charset value (RFC 7231 allows quoting) is unwrapped, not dropped."""
    assert ResponseFactory._extract_encoding('text/html; charset="utf-8"') == "utf-8"
    assert ResponseFactory._extract_encoding('text/html; charset="ISO-8859-1"') == "ISO-8859-1"
    assert ResponseFactory._extract_encoding("text/html; charset='Shift_JIS'") == "Shift_JIS"
    assert ResponseFactory._extract_encoding('text/plain; charset="windows-1252"; boundary=x') == "windows-1252"


def test_browser_encoding_defaults_when_missing():
    """Fall back to the default when no charset is present or the header is empty."""
    assert ResponseFactory._extract_encoding("text/html") == "utf-8"
    assert ResponseFactory._extract_encoding("") == "utf-8"
    assert ResponseFactory._extract_encoding(None) == "utf-8"


@pytest.mark.parametrize(
    "header, expected",
    [
        ('text/plain; CHARSET = "ISO-8859-1"', "ISO-8859-1"),
        ("text/plain; charset = utf-16", "utf-16"),
        ('text/plain; charset=""', "utf-8"),
        ('text/plain; note="charset=utf-16"', "utf-8"),
        ("text/plain; x-charset=utf-16", "utf-8"),
        ("text/plain; charset*=utf-8''UTF-16", "UTF-16"),
    ],
)
def test_browser_encoding_header_parameters(header, expected):
    assert ResponseFactory._extract_encoding(header) == expected


def test_browser_encoding_custom_default():
    assert ResponseFactory._extract_encoding(None, "ISO-8859-1") == "ISO-8859-1"
    assert ResponseFactory._extract_encoding('text/plain; charset=""', "ISO-8859-1") == "ISO-8859-1"


class TestConstructProxyDict:
    """Test proxy dictionary construction"""

    def test_proxy_string_basic(self):
        """Test a basic proxy string"""
        result = construct_proxy_dict("http://proxy.example.com:8080")

        expected = {"server": "http://proxy.example.com:8080", "username": "", "password": ""}
        assert result == expected

    def test_proxy_string_with_auth(self):
        """Test proxy string with authentication"""
        result = construct_proxy_dict("http://user:pass@proxy.example.com:8080")

        expected = {"server": "http://proxy.example.com:8080", "username": "user", "password": "pass"}
        assert result == expected

    def test_proxy_string_with_percent_encoded_auth(self):
        """Test proxy string with percent-encoded credentials"""
        result = construct_proxy_dict("http://user%40mail.com:p%40ss%3Aw0rd%2F@proxy.example.com:8080")

        expected = {"server": "http://proxy.example.com:8080", "username": "user@mail.com", "password": "p@ss:w0rd/"}
        assert result == expected

    def test_proxy_string_with_ipv6_host(self):
        """Test that an IPv6 proxy host keeps its brackets"""
        result = construct_proxy_dict("http://user:pass@[2001:db8::1]:8080")

        expected = {"server": "http://[2001:db8::1]:8080", "username": "user", "password": "pass"}
        assert result == expected

    def test_proxy_string_with_ipv6_host_without_port(self):
        """Test an IPv6 proxy string that has no port"""
        result = construct_proxy_dict("socks5://[::1]")

        expected = {"server": "socks5://[::1]", "username": "", "password": ""}
        assert result == expected

    def test_proxy_dict_input(self):
        """Test proxy dictionary input"""
        input_dict = {"server": "http://proxy.example.com:8080", "username": "user", "password": "pass"}
        result = construct_proxy_dict(input_dict)

        assert result == input_dict

    def test_proxy_dict_minimal(self):
        """Test minimal proxy dictionary"""
        input_dict = {"server": "http://proxy.example.com:8080"}
        result = construct_proxy_dict(input_dict)

        expected = {"server": "http://proxy.example.com:8080", "username": "", "password": ""}
        assert result == expected

    def test_invalid_proxy_string(self):
        """Test invalid proxy string"""
        with pytest.raises(ValueError):
            construct_proxy_dict("invalid-proxy-format")

    def test_invalid_proxy_dict(self):
        """Test invalid proxy dictionary"""
        with pytest.raises(TypeError):
            construct_proxy_dict({"invalid": "structure"})


class TestFingerprintFunctions:
    """Test fingerprint generation functions"""

    def test_get_os_name(self):
        """Test OS name detection"""
        result = get_os_name()

        assert result in SUPPORTED_OPERATING_SYSTEMS or result == SUPPORTED_OPERATING_SYSTEMS

    def test_generate_headers_basic(self):
        """Test basic header generation"""
        headers = generate_headers()

        assert isinstance(headers, dict)
        assert "User-Agent" in headers
        assert len(headers["User-Agent"]) > 0

    def test_generate_headers_browser_mode(self):
        """Test header generation in browser mode"""
        headers = generate_headers(browser_mode=True)

        assert isinstance(headers, dict)
        assert "User-Agent" in headers

    def test_driven_browser_version(self):
        """Test that the driven Chromium version is read from the installed automation package"""
        assert isinstance(driven_browser_version(), int)
        assert driven_browser_version("not_a_real_package") is None

    @pytest.mark.parametrize("browser_mode", [True, "chrome"])
    def test_browser_useragent_follows_the_driven_browser(self, monkeypatch, browser_mode):
        """Test that both browser-facing User-Agents track the real driven version, not the fingerprints data"""
        monkeypatch.setattr(fingerprints, "get_os_name", lambda: "macos")
        # A version far above anything the fingerprints data ships, to prove the data no longer caps it
        monkeypatch.setattr(fingerprints, "driven_browser_version", lambda *args: 999)

        assert "Chrome/999.0.0.0" in generate_headers(browser_mode=browser_mode)["User-Agent"]

    def test_http_mode_useragent_is_not_rewritten(self, monkeypatch):
        """Test that the HTTP-mode User-Agent keeps its fingerprints version since it isn't fed to a browser"""
        monkeypatch.setattr(fingerprints, "get_os_name", lambda: "macos")
        monkeypatch.setattr(fingerprints, "driven_browser_version", lambda *args: 999)
        useragent = "Mozilla/5.0 Chrome/149.0.9999.0"
        monkeypatch.setattr(
            fingerprints,
            "HeaderGenerator",
            Mock(return_value=Mock(generate=Mock(return_value={"User-Agent": useragent}))),
        )

        assert generate_headers(browser_mode=False)["User-Agent"] == useragent

    def test_browser_mode_useragent_falls_back_without_a_driven_version(self, monkeypatch):
        """Test that the generated User-Agent is kept when the driven version cannot be read"""
        monkeypatch.setattr(fingerprints, "get_os_name", lambda: "macos")
        monkeypatch.setattr(fingerprints, "driven_browser_version", lambda *args: None)
        useragent = "Mozilla/5.0 Chrome/149.0.0.0"
        monkeypatch.setattr(
            fingerprints,
            "HeaderGenerator",
            Mock(return_value=Mock(generate=Mock(return_value={"User-Agent": useragent}))),
        )

        assert generate_headers(browser_mode=True)["User-Agent"] == useragent

    def test_generate_headers_survives_unavailable_minimum(self, monkeypatch):
        """Test that generation falls back instead of crashing when the data has nothing at or above the minimum"""
        monkeypatch.setattr(fingerprints, "get_os_name", lambda: "macos")
        monkeypatch.setattr(fingerprints, "MINIMUM_VERSION", 9999)

        assert "Chrome/" in generate_headers(browser_mode=True)["User-Agent"]

    @pytest.mark.parametrize("os_name", ["linux", "macos", "windows"])
    def test_generate_headers_desktop_os_stays_desktop(self, monkeypatch, os_name):
        """Test that desktop OSes never get a mobile User-Agent"""
        monkeypatch.setattr(fingerprints, "get_os_name", lambda: os_name)
        useragent = generate_headers(browser_mode=True)["User-Agent"]

        assert "Android" not in useragent
        assert "Mobile" not in useragent

    def test_generate_headers_android_is_mobile(self, monkeypatch):
        """Test that Android hosts get a mobile User-Agent instead of a desktop one"""
        monkeypatch.setattr(fingerprints, "get_os_name", lambda: "android")

        for browser_mode in (False, True, "chrome"):
            assert "Android" in generate_headers(browser_mode=browser_mode)["User-Agent"]

    def test_generate_headers_unknown_os(self, monkeypatch):
        """Test that header generation still works when the OS can't be detected"""
        monkeypatch.setattr(fingerprints, "get_os_name", lambda: SUPPORTED_OPERATING_SYSTEMS)
        headers = generate_headers(browser_mode=True)

        assert len(headers["User-Agent"]) > 0


class TestResponse:
    """Test Response class functionality"""

    def test_response_creation(self):
        """Test Response object creation"""
        response = Response(
            url="https://example.com",
            content="<html><body>Test</body></html>",
            status=200,
            reason="OK",
            cookies={"session": "abc123"},
            headers={"Content-Type": "text/html"},
            request_headers={"User-Agent": "Test"},
            encoding="utf-8",
        )

        assert response.url == "https://example.com"
        assert response.status == 200
        assert response.reason == "OK"
        assert response.cookies == {"session": "abc123"}


class TestBlockAdsConfig:
    def test_block_ads_leaves_blocked_domains_none(self):
        from scrapling.engines._browsers._validators import PlaywrightConfig

        config = PlaywrightConfig(block_ads=True)
        assert config.block_ads is True
        assert config.blocked_domains is None

    def test_block_ads_false_leaves_blocked_domains_none(self):
        from scrapling.engines._browsers._validators import PlaywrightConfig

        config = PlaywrightConfig(block_ads=False)
        assert config.blocked_domains is None

    def test_block_ads_keeps_only_user_domains(self):
        from scrapling.engines._browsers._validators import PlaywrightConfig

        user_domains = {"my-custom-block.com"}
        config = PlaywrightConfig(block_ads=True, blocked_domains=user_domains)
        assert config.block_ads is True
        assert config.blocked_domains == {"my-custom-block.com"}

    def test_block_ads_does_not_modify_original_set(self):
        from scrapling.engines._browsers._validators import PlaywrightConfig

        user_domains = {"my-custom-block.com"}
        _ = PlaywrightConfig(block_ads=True, blocked_domains=user_domains)
        assert len(user_domains) == 1

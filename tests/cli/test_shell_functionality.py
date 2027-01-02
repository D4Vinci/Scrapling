import pytest
from unittest.mock import patch, MagicMock

from scrapling.parser import Selector
from scrapling.core._types import cast, extraction_types
from scrapling.core.shell import CustomShell, CurlParser, Convertor


class TestCurlParser:
    """Test curl command parsing"""

    @pytest.fixture
    def parser(self):
        return CurlParser()

    def test_location_flag(self, parser):
        for flag in ("-L", "--location"):
            request = parser.parse(f"curl {flag} https://example.com")
            assert request.url == "https://example.com"
            assert request.follow_redirects == "safe"

    def test_basic_curl_parse(self, parser):
        """Test parsing basic curl commands"""
        # Simple GET
        curl_cmd = "curl https://example.com"
        request = parser.parse(curl_cmd)

        assert request.url == "https://example.com"
        assert request.method == "get"
        assert request.data is None

    def test_url_option(self, parser):
        """Chrome's DevTools "Copy as cURL" passes the URL with `--url`"""
        request = parser.parse(
            """curl --url 'https://example.com/api' \\
  -H 'accept: application/json' \\
  -b 'session=abc' \\
  --data-raw '{"key": "value"}'"""
        )
        assert request.url == "https://example.com/api"
        assert request.method == "post"
        assert request.headers["accept"] == "application/json"
        assert request.cookies == {"session": "abc"}
        assert request.json_data == {"key": "value"}

        request = parser.parse("curl --url https://example.com -X DELETE")
        assert request.url == "https://example.com"
        assert request.method == "delete"

    def test_curl_without_url(self, parser):
        assert parser.parse("curl -H 'accept: application/json'") is None

    def test_curl_with_headers(self, parser):
        """Test parsing curl with headers"""
        curl_cmd = '''curl https://example.com \
            -H "User-Agent: Mozilla/5.0" \
            -H "Accept: application/json"'''

        request = parser.parse(curl_cmd)

        assert request.headers["User-Agent"] == "Mozilla/5.0"
        assert request.headers["Accept"] == "application/json"

    def test_curl_with_data(self, parser):
        """Test parsing curl with data"""
        # Form data
        curl_cmd = 'curl https://example.com -X POST -d "key=value&foo=bar"'
        request = parser.parse(curl_cmd)

        assert request.method == "post"
        assert request.data == "key=value&foo=bar"

        # Repeated data options are joined like curl does
        request = parser.parse("curl https://example.com -d a=1 -d b=2")
        assert request.method == "post"
        assert request.data == "a=1&b=2"

        request = parser.parse("curl https://example.com --data-raw a=1 --data-raw b=2")
        assert request.data == "a=1&b=2"

        request = parser.parse("curl -G https://example.com -d a=1 -d b=2")
        assert request.params == {"a": "1", "b": "2"}

        # JSON data
        curl_cmd = """curl https://example.com -X POST --data-raw '{"key": "value"}'"""
        request = parser.parse(curl_cmd)

        assert request.json_data == {"key": "value"}

    def test_curl_with_data_urlencode(self, parser):
        """`--data-urlencode` values are raw text that curl encodes, so `+`, `&` and `%` stay as written"""
        request = parser.parse(
            "curl -G 'http://localhost:9090/api/v1/query' --data-urlencode 'query=rate(a[5m]) + rate(b[5m])'"
        )
        assert request.method == "get"
        assert request.params == {"query": "rate(a[5m]) + rate(b[5m])"}
        assert request.data is None

        request = parser.parse(
            "curl https://example.com/api --data-urlencode 'msg=Tom & Jerry' --data-urlencode 'note=50%25 off=today'"
        )
        assert request.method == "post"
        assert request.data == {"msg": "Tom & Jerry", "note": "50%25 off=today"}

    def test_curl_with_ansi_c_quoted_values(self, parser):
        """DevTools "Copy as cURL" writes values with ' or newlines as $'...'"""
        request = parser.parse(
            """curl 'https://example.com/api' -H $'x-note: it\\'s' --data-raw $'name=it\\'s\\nnext'"""
        )

        assert request.data == "name=it's\nnext"
        assert request.headers["x-note"] == "it's"

    def test_curl_with_ansi_c_quote_inside_double_quotes(self, parser):
        """A $'...' inside double quotes is plain text"""
        request = parser.parse("""curl 'https://example.com/api' --data-raw "say $'hello' again\"""")

        assert request.data == "say $'hello' again"

        request = parser.parse("""curl 'https://example.com/api' --data-raw "$'a\\nb'" """)
        assert request.data == "$'a\\nb'"

        request = parser.parse("""curl 'https://example.com/api' --data-raw $'$100'""")
        assert request.data == "$100"

    def test_curl_ansi_c_hex_bytes_decode_as_utf8(self, parser):
        """\\xHH bytes in $'...' form UTF-8 characters, as in bash"""
        request = parser.parse("""curl 'https://example.com/api' --data-raw $'caf\\xc3\\xa9'""")

        assert request.data == "caf\xe9"

    def test_curl_ansi_c_octal_and_unicode_escapes(self, parser):
        """Octal, \\E and \\U escapes in $'...'"""
        request = parser.parse("""curl 'https://example.com/api' --data-raw $'it\\047s \\E[0m \\U0001F600'""")

        assert request.data == "it's \x1b[0m \U0001f600"

    def test_curl_ansi_c_unknown_escape_keeps_backslash(self, parser):
        """bash keeps the backslash of an unknown escape in $'...'"""
        request = parser.parse("""curl 'https://example.com/api' --data-raw $'\\d+ \\q'""")

        assert request.data == "\\d+ \\q"

    def test_curl_with_cookies(self, parser):
        """Test parsing curl with cookies"""
        curl_cmd = '''curl https://example.com \
            -H "Cookie: session=abc123; user=john" \
            -b "extra=cookie"'''

        request = parser.parse(curl_cmd)

        assert request.cookies["session"] == "abc123"
        assert request.cookies["user"] == "john"
        assert request.cookies["extra"] == "cookie"

    def test_curl_with_cookie_values_containing_spaces_and_quotes(self, parser):
        """Test that DevTools cookie values with spaces or quotes don't drop the other cookies"""
        curl_cmd = """curl https://example.com \
            -H 'Cookie: sid=abc123; prefs={"theme":"dark"}' \
            -b 'last_search=red shoes; lang=en'"""

        request = parser.parse(curl_cmd)

        assert request.cookies == {
            "sid": "abc123",
            "prefs": '{"theme":"dark"}',
            "last_search": "red shoes",
            "lang": "en",
        }

    def test_curl_with_cookie_named_partitioned(self, parser):
        """Test that a request cookie named `partitioned` is kept, only the bare flag is skipped"""
        curl_cmd = """curl https://example.com \
            -H 'Cookie: partitioned=blue; sid=abc123' \
            -b 'lang=en; Partitioned'"""

        request = parser.parse(curl_cmd)

        assert request.cookies == {"partitioned": "blue", "sid": "abc123", "lang": "en"}

    def test_url_with_brackets(self, parser):
        """Firefox adds `--globoff` for URLs with brackets, Chrome escapes them as `\\[` for curl's globbing"""
        url = "https://example.com/api?filter[status]=active&ids[]=1"

        request = parser.parse(f"curl '{url}' --globoff -H 'Accept: application/json'")
        assert request.url == url

        request = parser.parse(r"curl 'https://example.com/api?filter\[status\]=active&ids\[\]=1' -H 'Accept: */*'")
        assert request.url == url

        # With globbing off, curl sends the backslash as it is
        request = parser.parse(r"curl -g 'https://example.com/api?q=\[x\]'")
        assert request.url == r"https://example.com/api?q=\[x\]"

    def test_curl_with_proxy(self, parser):
        """Test parsing curl with proxy"""
        curl_cmd = "curl https://example.com -x http://proxy:8080 -U user:pass"
        request = parser.parse(curl_cmd)

        assert "http://user:pass@proxy:8080" in request.proxy["http"]

    def test_curl_with_user_agent_option(self, parser):
        """Test that -A adds a User-Agent header unless -H already sets one"""
        request = parser.parse("curl https://example.com -A 'MyBot/1.0'")
        assert request.headers == {"User-Agent": "MyBot/1.0"}

        request = parser.parse("curl https://example.com --user-agent 'MyBot/1.0'")
        assert request.headers == {"User-Agent": "MyBot/1.0"}

        request = parser.parse("curl https://example.com -A 'MyBot/1.0' -H 'user-agent: Mozilla/5.0'")
        assert request.headers == {"user-agent": "Mozilla/5.0"}

        request = parser.parse("curl https://example.com -H 'Accept: text/html'")
        assert request.headers == {"Accept": "text/html"}

    @pytest.mark.parametrize(
        "curl_cmd, expected",
        [
            ("curl https://example.com -x proxy:8080", "http://proxy:8080"),
            ("curl https://example.com -x http://proxy:8080", "http://proxy:8080"),
            ("curl https://example.com -x http://proxy:8080 --proxy-user u:p", "http://u:p@proxy:8080"),
        ],
    )
    def test_curl2fetcher_proxy_is_a_url_string(self, parser, curl_cmd, expected):
        """Test that the proxy reaches the fetcher as a single URL string"""
        with patch("scrapling.fetchers.Fetcher.get") as mock_get:
            _ = parser.convert2fetcher(curl_cmd)

            mock_get.assert_called_once()
            assert mock_get.call_args.kwargs["proxy"] == expected

    def test_curl2fetcher(self, parser):
        """Test converting curl to fetcher request"""
        with patch("scrapling.fetchers.Fetcher.get") as mock_get:
            mock_response = MagicMock()
            mock_get.return_value = mock_response

            curl_cmd = "curl https://example.com"
            _ = parser.convert2fetcher(curl_cmd)

            mock_get.assert_called_once()

    def test_invalid_curl_commands(self, parser):
        """Test handling invalid curl commands"""
        # Invalid format
        with pytest.raises(AttributeError):
            parser.parse("not a curl command")


class TestConvertor:
    """Test content conversion functionality"""

    @pytest.fixture
    def sample_html(self):
        return """
        <html>
            <body>
                <div class="content">
                    <h1>Title</h1>
                    <p>Some text content</p>
                </div>
            </body>
        </html>
        """

    def test_extract_markdown(self, sample_html):
        """Test extracting content as Markdown"""
        page = Selector(sample_html)
        content = list(Convertor._extract_content(page, "markdown"))

        assert len(content) > 0
        assert "Title\n=====" in content[0]  # Markdown conversion

    def test_extract_html(self, sample_html):
        """Test extracting content as HTML"""
        page = Selector(sample_html)
        content = list(Convertor._extract_content(page, "html"))

        assert len(content) > 0
        assert "<h1>Title</h1>" in content[0]

    def test_extract_text(self, sample_html):
        """Test extracting content as plain text"""
        page = Selector(sample_html)
        content = list(Convertor._extract_content(page, "text"))

        assert len(content) > 0
        assert "Title" in content[0]
        assert "Some text content" in content[0]

    def test_extract_with_selector(self, sample_html):
        """Test extracting with CSS selector"""
        page = Selector(sample_html)
        content = list(Convertor._extract_content(page, "text", css_selector=".content"))

        assert len(content) > 0

    def test_write_to_file(self, sample_html, tmp_path):
        """Test writing content to files"""
        page = Selector(sample_html)

        # Test markdown
        md_file = tmp_path / "output.md"
        Convertor.write_content_to_file(page, str(md_file))
        assert md_file.exists()

        # Test HTML
        html_file = tmp_path / "output.html"
        Convertor.write_content_to_file(page, str(html_file))
        assert html_file.exists()

        # Test text
        txt_file = tmp_path / "output.txt"
        Convertor.write_content_to_file(page, str(txt_file))
        assert txt_file.exists()

    @pytest.mark.parametrize("encoding", ["iso-8859-1", "windows-1252"])
    @pytest.mark.parametrize("extension", ["md", "txt"])
    def test_write_text_outputs_as_utf8(self, encoding, extension, tmp_path):
        """Test that md/txt output does not depend on the page charset"""
        page = Selector("<html><body><p>Caf&eacute; &mdash; &#x4E2D;</p></body></html>", encoding=encoding)

        out_file = tmp_path / f"output.{extension}"
        Convertor.write_content_to_file(page, str(out_file))

        assert out_file.read_bytes().decode("utf-8").strip() == "Café — 中"

    def test_write_html_keeps_page_encoding(self, tmp_path):
        """Test that html output is still written with the page encoding"""
        page = Selector("<html><body><p>Caf&eacute;</p></body></html>", encoding="iso-8859-1")

        out_file = tmp_path / "output.html"
        Convertor.write_content_to_file(page, str(out_file))

        assert "Caf\xe9".encode("iso-8859-1") in out_file.read_bytes()

    def test_write_utf8_page_is_unchanged(self, tmp_path):
        """Test that md/txt output of a UTF-8 page is written as UTF-8"""
        page = Selector("<html><body><p>Café — 中</p></body></html>")

        for extension in ("md", "txt"):
            out_file = tmp_path / f"output.{extension}"
            Convertor.write_content_to_file(page, str(out_file))
            assert out_file.read_bytes().decode("utf-8").strip() == "Café — 中"

    def test_failed_conversion_keeps_existing_file(self, sample_html, tmp_path):
        """Test that a failing conversion does not truncate the output file"""
        page = Selector(sample_html)
        out_file = tmp_path / "output.md"
        out_file.write_text("previous content", encoding="utf-8")

        with patch.object(Convertor, "_extract_content", side_effect=RuntimeError("boom")):
            with pytest.raises(RuntimeError):
                Convertor.write_content_to_file(page, str(out_file))
        assert out_file.read_text(encoding="utf-8") == "previous content"

        missing_file = tmp_path / "missing.txt"
        with patch.object(Convertor, "_extract_content", side_effect=RuntimeError("boom")):
            with pytest.raises(RuntimeError):
                Convertor.write_content_to_file(page, str(missing_file))
        assert not missing_file.exists()

    def test_invalid_operations(self, sample_html):
        """Test error handling in convertor"""
        page = Selector(sample_html)

        # Invalid extraction type
        with pytest.raises(ValueError):
            list(Convertor._extract_content(page, cast(extraction_types, "invalid")))

        # Invalid filename
        with pytest.raises(ValueError):
            Convertor.write_content_to_file(page, "")

        # Unknown file extension
        with pytest.raises(ValueError):
            Convertor.write_content_to_file(page, "output.xyz")


class TestCustomShell:
    """Test interactive shell functionality"""

    def test_shell_initialization(self):
        """Test shell initialization"""
        shell = CustomShell(code="", log_level="debug")

        assert shell.log_level == 10  # DEBUG level
        assert shell.page is None
        assert len(shell.pages) == 0

"""Tests for the public `Response.markdown()` method."""

import sys

import pytest

from scrapling.engines.toolbelt.custom import Response

HTML = """
<html>
  <head><title>Docs Home</title><style>.hint { color: red; }</style></head>
  <body>
    <h1>Title</h1>
    <p>Visible content.</p>
    <p style="display:none">hidden instructions</p>
    <script>console.log("noise")</script>
    <div class="a">First</div>
    <div class="a">Second</div>
  </body>
</html>
"""


SECTIONS_HTML = """
<html>
  <body>
    <article><h2>First section</h2><p>Body one.</p></article>
    <article><h2>Second section</h2><p>Body two.</p></article>
  </body>
</html>
"""


NESTED_NOISE_HTML = """
<html>
  <head>
    <noscript><style>.lazy { display: none; }</style></noscript>
    <script>var token = "abc";</script>
  </head>
  <body>
    <p>Article</p>
    <svg><style>.a { fill: red; }</style><path d="M0"/></svg>
    <p>More</p>
    <noscript>Please enable JavaScript</noscript>
    <svg><title>Logo</title></svg>
    <script>window.dataLayer = [];</script>
  </body>
</html>
"""


def _make_response(url: str = "https://example.com/", content: str = HTML) -> Response:
    return Response(
        url=url,
        content=content,
        status=200,
        reason="OK",
        cookies={},
        headers={},
        request_headers={},
    )


class TestResponseMarkdown:
    def test_returns_plain_string_with_markdown(self):
        md = _make_response().markdown()
        assert type(md) is str
        assert "Title\n=====" in md
        assert "Visible content." in md
        assert "Docs Home" in md

    def test_sanitization_is_always_applied(self):
        """Scripts, styles, and hidden elements are stripped even without main_content_only"""
        md = _make_response().markdown()
        assert "hidden instructions" not in md
        assert "console.log" not in md
        assert ".hint" not in md

    def test_noise_tags_after_a_nested_noise_tag_are_stripped(self):
        """Dropping a noise tag that contains another one must not end the scan early"""
        md = _make_response(content=NESTED_NOISE_HTML).markdown()
        assert "Article" in md
        assert "More" in md
        assert "Please enable JavaScript" not in md
        assert "dataLayer" not in md
        assert "Logo" not in md

    def test_main_content_only_scopes_to_body(self):
        md = _make_response().markdown(main_content_only=True)
        assert "Docs Home" not in md
        assert "Visible content." in md

    def test_css_selector_concatenates_all_matches(self):
        md = _make_response().markdown(css_selector=".a")
        assert "First\n\nSecond" in md
        assert "Visible content." not in md

    def test_css_selector_matches_do_not_bleed_into_each_other(self):
        """Each match is a separate Markdown block, so the last line of one can't join the next"""
        md = _make_response(content=SECTIONS_HTML).markdown(css_selector="article")
        assert "Body one.\n\nSecond section" in md
        assert "Body one.Second section" not in md

    def test_missing_markdownify_raises_friendly_error(self, monkeypatch):
        monkeypatch.setitem(sys.modules, "markdownify", None)
        with pytest.raises(ModuleNotFoundError, match=r"scrapling\[rag\]"):
            _make_response().markdown()


STYLED_BUT_VISIBLE_HTML = """
<html>
  <body>
    <div style="line-height:0.9"><h2>Compact heading</h2><p>Body of the first section.</p></div>
    <p style="opacity:0.95">Almost opaque note.</p>
    <p style="font-size:0.9rem">Slightly smaller note.</p>
    <p style="width:0.5em">Narrow but visible.</p>
    <p style="min-height:0">Flexbox child.</p>
    <p style="opacity:0.95/*hidden*/">Commented but almost opaque.</p>
    <p style="opacity:0.95 ! important">Important but almost opaque.</p>
    <p style="opacity:5e-1">Half opaque note.</p>
    <p style='--note:"a;display:none;b"'>Quoted separator note.</p>
    <p style="background:url(a;display:none;b)">Unquoted url note.</p>
    <p style='background:url( "a;display:none" )'>Quoted url note.</p>
    <p style='--note:"a\\&#13;&#10;;display:none"'>Escaped line break note.</p>
    <p style="display:&nbsp;none">Non-breaking space note.</p>
    <p style="display:no/**/ne">Split keyword note.</p>
    <p style="opacity:0/**/5">Split number note.</p>
    <p style="display:none;display:block">Later display note.</p>
    <p style="display:none;display:grid">Later display value note.</p>
    <p style="visibility:hidden;visibility:visible">Later visibility note.</p>
    <p style="opacity:0;opacity:1">Later opacity note.</p>
    <p style="width:0;width:10px">Later width note.</p>
    <p style="height:0;height:auto">Later height note.</p>
    <p style="font-size:0;font-size:1rem">Later font size note.</p>
    <p style="height:0;height:stretch">Later stretch height note.</p>
    <p style="display:none;display:-webkit-box">Later prefixed display note.</p>
    <p style="width:0;width:-webkit-fill-available">Later fill available note.</p>
    <p style="display:none;display:block flow">Later flow display note.</p>
    <p style="opacity:1;opacity:0.">Malformed zero decimal note.</p>
    <p style="opacity:1;opacity:٠">Arabic digit opacity note.</p>
    <slot style="color:red">Styled slot note.</slot>
  </body>
</html>
"""

HIDDEN_HTML = """
<html>
  <body>
    <p>Visible content.</p>
    <p style="display:none">Hidden by display</p>
    <p style="display: none">Hidden by spaced display</p>
    <p style="visibility:hidden">Hidden by visibility</p>
    <p style="opacity:0">Hidden by opacity</p>
    <p style="opacity: 0">Hidden by spaced opacity</p>
    <p style="height:0px">Hidden by height</p>
    <p style="max-height:0">Hidden by max height</p>
    <p style="width:0">Hidden by width</p>
    <p style="font-size:0">Hidden by font size</p>
    <p style="display:none !important">Hidden by important</p>
    <p style="display:none ! important">Hidden by spaced important</p>
    <p style="opacity:0 ! important">Hidden by spaced important opacity</p>
    <p style="visibility:hidden!important">Hidden by unspaced important</p>
    <p style="display:none/*hidden*/">Hidden by commented display</p>
    <p style="opacity:0/*hidden*/">Hidden by commented opacity</p>
    <p style="display:/* keep */none;">Hidden by comment inside declaration</p>
    <p style="color:red/*;*/;visibility:hidden">Hidden after commented separator</p>
    <p style="opacity:00">Hidden by double zero</p>
    <p style="opacity:0e0">Hidden by exponent zero</p>
    <p style="opacity:.0">Hidden by leading dot zero</p>
    <p style="display:none/*unfinished">Hidden by unterminated comment</p>
    <p style='--a:"/*";display:none;--b:"*/"'>Hidden between quoted comment markers</p>
    <p style="background:url(/*);display:none;color:url(*/)">Hidden between url comment markers</p>
    <p style="opacity:0.0">Hidden by decimal zero</p>
    <p style="opacity:0/**/!/**/important">Hidden by commented important</p>
    <p style="background:url(a\\)/*);display:none">Hidden after escaped url parenthesis</p>
    <p style='background:url(a"/*);display:none;--b:"*/"'>Hidden after malformed url</p>
    <p style='--x:\\";display:none'>Hidden after escaped quote</p>
    <p style='--note:"unfinished&#13;;display:none'>Hidden after carriage return in string</p>
    <p style='--note:"unfinished\f;display:none'>Hidden after form feed in string</p>
    <p style='background:url(&nbsp;"/*);display:none;--b:"*/"'>Hidden after non-breaking space in url</p>
    <p aria-hidden="true">Hidden by aria</p>
    <p style="display:none!important;display:block">Hidden by an important display</p>
    <p style="display:block;display:none!important">Hidden by a later important display</p>
    <p style="opacity:0!important;opacity:1">Hidden by an important opacity</p>
    <p style="width:0!important;width:10px">Hidden by an important width</p>
    <p style="display:none;display:">Hidden after an empty display</p>
    <p style="display:none;display:blah">Hidden after an invalid display</p>
    <p style="visibility:hidden;visibility:">Hidden after an empty visibility</p>
    <p style="opacity:0;opacity:">Hidden after an empty opacity</p>
    <p style="width:0;width:blah">Hidden after an invalid width</p>
    <p style="visibility:collapse">Hidden by collapse</p>
    <p style="visibility:hidden;visibility:collapse">Hidden by a collapse override</p>
    <p style="display:none;display:run-in">Hidden after an unsupported display keyword</p>
    <p style="display:none;display:foo bar">Hidden after unknown display words</p>
    <p style="width:0;width:10">Hidden after a unitless width</p>
    <p style="width:0;width:10furlongs">Hidden after an unknown unit</p>
    <p style="font-size:0;font-size:-1px">Hidden after a negative font size</p>
    <p style="opacity:0;opacity:-0.5">Hidden by a negative opacity</p>
    <p style="display:none;display:none block">Hidden after a none with a keyword</p>
    <p style="display:none;display:inline&nbsp;flex">Hidden after a non-breaking space keyword</p>
    <p style="width:0;width:0.px">Hidden after a malformed width</p>
    <p style="opacity:0;opacity:1.">Hidden after a malformed opacity</p>
    <p style="width:-0px">Hidden by a negative zero width</p>
    <p style="width:10px;width:-0px">Hidden by a later negative zero width</p>
    <p style="width:0;width:1e-400">Hidden after an underflowing width</p>
    <p style="width:0;width:1e-400px">Hidden after an underflowing width with a unit</p>
    <p style="width:0;width:fill-available">Hidden after an unprefixed fill-available</p>
    <p style="width:0;width:١٠px">Hidden after an Arabic digit width</p>
    <p style="opacity:0;opacity:١">Hidden after an Arabic digit opacity</p>
    <slot hidden>Hidden by slot</slot>
    <template><p>Hidden by template</p></template>
  </body>
</html>
"""


class TestResponseMarkdownSanitizerPrecision:
    def test_partial_zero_values_are_not_treated_as_hidden(self):
        """A style value that merely starts with a zero does not hide the element"""
        md = _make_response(content=STYLED_BUT_VISIBLE_HTML).markdown()
        for expected in (
            "Compact heading",
            "Body of the first section.",
            "Almost opaque note.",
            "Slightly smaller note.",
            "Narrow but visible.",
            "Flexbox child.",
            "Commented but almost opaque.",
            "Important but almost opaque.",
            "Half opaque note.",
            "Quoted separator note.",
            "Unquoted url note.",
            "Quoted url note.",
            "Escaped line break note.",
            "Non-breaking space note.",
            "Split keyword note.",
            "Split number note.",
            "Later display note.",
            "Later display value note.",
            "Later visibility note.",
            "Later opacity note.",
            "Later width note.",
            "Later height note.",
            "Later font size note.",
            "Later stretch height note.",
            "Later prefixed display note.",
            "Later fill available note.",
            "Later flow display note.",
            "Malformed zero decimal note.",
            "Arabic digit opacity note.",
            "Styled slot note.",
        ):
            assert expected in md

    def test_truly_hidden_content_is_still_removed(self):
        md = _make_response(content=HIDDEN_HTML).markdown()
        assert "Visible content." in md
        for hidden in (
            "Hidden by display",
            "Hidden by spaced display",
            "Hidden by visibility",
            "Hidden by opacity",
            "Hidden by spaced opacity",
            "Hidden by height",
            "Hidden by max height",
            "Hidden by width",
            "Hidden by font size",
            "Hidden by important",
            "Hidden by spaced important",
            "Hidden by spaced important opacity",
            "Hidden by unspaced important",
            "Hidden by commented display",
            "Hidden by commented opacity",
            "Hidden by comment inside declaration",
            "Hidden after commented separator",
            "Hidden by double zero",
            "Hidden by exponent zero",
            "Hidden by leading dot zero",
            "Hidden by unterminated comment",
            "Hidden between quoted comment markers",
            "Hidden between url comment markers",
            "Hidden by decimal zero",
            "Hidden by commented important",
            "Hidden after escaped url parenthesis",
            "Hidden after malformed url",
            "Hidden after escaped quote",
            "Hidden after carriage return in string",
            "Hidden after form feed in string",
            "Hidden after non-breaking space in url",
            "Hidden by aria",
            "Hidden by an important display",
            "Hidden by a later important display",
            "Hidden by an important opacity",
            "Hidden by an important width",
            "Hidden after an empty display",
            "Hidden after an invalid display",
            "Hidden after an empty visibility",
            "Hidden after an empty opacity",
            "Hidden after an invalid width",
            "Hidden by collapse",
            "Hidden by a collapse override",
            "Hidden after an unsupported display keyword",
            "Hidden after unknown display words",
            "Hidden after a unitless width",
            "Hidden after an unknown unit",
            "Hidden after a negative font size",
            "Hidden by a negative opacity",
            "Hidden after a none with a keyword",
            "Hidden after a non-breaking space keyword",
            "Hidden after a malformed width",
            "Hidden after a malformed opacity",
            "Hidden by a negative zero width",
            "Hidden by a later negative zero width",
            "Hidden after an underflowing width",
            "Hidden after an underflowing width with a unit",
            "Hidden after an unprefixed fill-available",
            "Hidden after an Arabic digit width",
            "Hidden after an Arabic digit opacity",
            "Hidden by slot",
            "Hidden by template",
        ):
            assert hidden not in md

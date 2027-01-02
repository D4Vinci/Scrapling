from html import escape

import pytest

from scrapling import Selector


@pytest.mark.parametrize("selection", ["css", "xpath"])
@pytest.mark.parametrize("full_path", [False, True])
@pytest.mark.parametrize(
    "html, target_css, expected_css, expected_xpath",
    [
        pytest.param(
            "<section><p>A</p><p>B</p></section>",
            "p:first-of-type",
            "body > section > p:nth-of-type(1)",
            "//body/section/p[1]",
            id="first-sibling",
        ),
        pytest.param(
            "<section><p>A</p><p>B</p></section>",
            "p:nth-of-type(2)",
            "body > section > p:nth-of-type(2)",
            "//body/section/p[2]",
            id="second-sibling",
        ),
        pytest.param(
            "<section><p>A</p></section><section><p>B</p></section>",
            "section:first-of-type > p",
            "body > section:nth-of-type(1) > p",
            "//body/section[1]/p",
            id="first-ancestor",
        ),
        pytest.param(
            "<section><p>A</p></section><section><p>B</p></section>",
            "section:nth-of-type(2) > p",
            "body > section:nth-of-type(2) > p",
            "//body/section[2]/p",
            id="second-ancestor",
        ),
        pytest.param(
            "<section><span>before</span><p>A</p><em>between</em><p>B</p></section>",
            "p:first-of-type",
            "body > section > p:nth-of-type(1)",
            "//body/section/p[1]",
            id="first-sibling-mixed-tags",
        ),
        pytest.param(
            "<section><span>before</span><p>A</p><em>between</em><p>B</p></section>",
            "p:nth-of-type(2)",
            "body > section > p:nth-of-type(2)",
            "//body/section/p[2]",
            id="second-sibling-mixed-tags",
        ),
        pytest.param(
            "<section><span>before</span><p>A</p><em>after</em></section>",
            "p",
            "body > section > p",
            "//body/section/p",
            id="unique-tag",
        ),
        pytest.param(
            "<section><p>A</p><p>B</p></section><section><p>C</p></section>",
            "section:first-of-type > p:first-of-type",
            "body > section:nth-of-type(1) > p:nth-of-type(1)",
            "//body/section[1]/p[1]",
            id="first-sibling-and-ancestor",
        ),
    ],
)
def test_generated_selectors_round_trip(html, target_css, expected_css, expected_xpath, selection, full_path):
    """Generated paths uniquely select the original element at every level."""
    page = Selector(f"<html><body>{html}</body></html>")
    target = page.css(target_css).first
    property_name = f"generate_{'full_' if full_path else ''}{selection}_selector"

    generated = getattr(target, property_name)
    assert generated == (expected_css if selection == "css" else expected_xpath)
    matches = getattr(page, selection)(generated)
    assert len(matches) == 1
    assert matches.first._root is target._root


@pytest.mark.parametrize("selection", ["css", "xpath"])
@pytest.mark.parametrize("full_path", [False, True])
@pytest.mark.parametrize("target_css", ["#target", "#target > p:first-of-type"])
def test_generated_selectors_keep_id_shortcuts(selection, full_path, target_css):
    """IDs still terminate short paths and remain present once in full paths."""
    page = Selector('<html><body><section id="target"><p>A</p><p>B</p></section><section>C</section></body></html>')
    target = page.css(target_css).first
    property_name = f"generate_{'full_' if full_path else ''}{selection}_selector"

    if selection == "css":
        expected = "body > #target" if full_path else "#target"
        if target.tag == "p":
            expected += " > p:nth-of-type(1)"
    else:
        expected = "//body/*[@id='target']" if full_path else "//*[@id='target']"
        if target.tag == "p":
            expected += "/p[1]"

    generated = getattr(target, property_name)
    assert generated == expected
    matches = getattr(page, selection)(generated)
    assert len(matches) == 1
    assert matches.first._root is target._root


@pytest.mark.parametrize("selection", ["css", "xpath"])
@pytest.mark.parametrize("full_path", [False, True])
@pytest.mark.parametrize(
    "element_id, expected_css, expected_xpath",
    [
        pytest.param("re.compile", '[id="re.compile"]', "[@id='re.compile']", id="dot"),
        pytest.param("cite_note-:0", '[id="cite_note-:0"]', "[@id='cite_note-:0']", id="colon"),
        pytest.param(":r1:", '[id=":r1:"]', "[@id=':r1:']", id="react-use-id"),
        pytest.param("History_(1990)", '[id="History_(1990)"]', "[@id='History_(1990)']", id="parentheses"),
        pytest.param("Metro,_tram", '[id="Metro,_tram"]', "[@id='Metro,_tram']", id="comma"),
        pytest.param("two words", '[id="two words"]', "[@id='two words']", id="space"),
        pytest.param("O'Neil", """[id="O'Neil"]""", """[@id="O'Neil"]""", id="apostrophe"),
        pytest.param('say"hi"', r'[id="say\"hi\""]', """[@id='say"hi"']""", id="double-quote"),
        pytest.param("a'b\"c", r"""[id="a'b\"c"]""", """[@id=concat('a', "'", 'b"c')]""", id="both-quotes"),
        pytest.param("über-uns_2", "#über-uns_2", "[@id='über-uns_2']", id="non-ascii-stays-plain"),
        pytest.param("42", "#42", "[@id='42']", id="leading-digit-stays-plain"),
    ],
)
def test_generated_selectors_escape_special_ids(element_id, expected_css, expected_xpath, selection, full_path):
    """IDs with characters that `#id` can't hold still produce selectors that select the original element."""
    page = Selector(f'<html><body><section><p>A</p><p id="{escape(element_id)}">B</p></section></body></html>')
    target = page.xpath("//p[2]").first
    assert target.attrib["id"] == element_id
    property_name = f"generate_{'full_' if full_path else ''}{selection}_selector"

    if selection == "css":
        expected = f"body > section > {expected_css}" if full_path else expected_css
    else:
        expected = f"//body/section/*{expected_xpath}" if full_path else f"//*{expected_xpath}"

    generated = getattr(target, property_name)
    assert generated == expected
    matches = getattr(page, selection)(generated)
    assert len(matches) == 1
    assert matches.first._root is target._root


@pytest.mark.parametrize(
    "selection, expected", [("css", '[id="a.b"] > p:nth-of-type(2)'), ("xpath", "//*[@id='C:\\dir']")]
)
def test_generated_selectors_with_a_backslash_id(selection, expected):
    """`cssselect` can't reliably unescape a backslash, so CSS uses the position, up to the parent's special ID."""
    page = Selector('<html><body><section id="a.b"><p>A</p><p id="C:\\dir">B</p></section></body></html>')
    target = page.xpath("//p[2]").first

    generated = getattr(target, f"generate_{selection}_selector")
    assert generated == expected
    matches = getattr(page, selection)(generated)
    assert len(matches) == 1
    assert matches.first._root is target._root

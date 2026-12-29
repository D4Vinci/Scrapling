import pickle
from json import JSONDecodeError

import pytest
from lxml.etree import fromstring
from cssselect import SelectorError, SelectorSyntaxError

from scrapling import Selector
from scrapling.core.custom_types import TextHandler


@pytest.fixture
def html_content():
    return """
    <html>
    <head>
        <title>Complex Web Page</title>
        <style>
            .hidden { display: none; }
        </style>
    </head>
    <body>
        <header>
            <nav>
                <ul>
                    <li><a href="#home">Home</a></li>
                    <li><a href="#about">About</a></li>
                    <li><a href="#contact">Contact</a></li>
                </ul>
            </nav>
        </header>
        <main>
            <section id="products" schema='{"jsonable": "data"}'>
                <h2>Products</h2>
                <div class="product-list">
                    <article class="product" data-id="1">
                        <h3>Product 1</h3>
                        <p class="description">This is product 1</p>
                        <span class="price">$10.99</span>
                        <div class="hidden stock">In stock: 5</div>
                    </article>
                    <article class="product" data-id="2">
                        <h3>Product 2</h3>
                        <p class="description">This is product 2</p>
                        <span class="price">$20.99</span>
                        <div class="hidden stock">In stock: 3</div>
                    </article>
                    <article class="product" data-id="3">
                        <h3>Product 3</h3>
                        <p class="description">This is product 3</p>
                        <span class="price">$15.99</span>
                        <div class="hidden stock">Out of stock</div>
                    </article>
                </div>
            </section>
            <section id="reviews">
                <h2>Customer Reviews</h2>
                <div class="review-list">
                    <div class="review" data-rating="5">
                        <p class="review-text">Great product!</p>
                        <span class="reviewer">John Doe</span>
                    </div>
                    <div class="review" data-rating="4">
                        <p class="review-text">Good value for money.</p>
                        <span class="reviewer">Jane Smith</span>
                    </div>
                </div>
            </section>
        </main>
        <footer>
            <p>&copy; 2024 Our Company</p>
        </footer>
        <script id="page-data" type="application/json">
            {"lastUpdated": "2024-09-22T10:30:00Z", "totalProducts": 3}
        </script>
    </body>
    </html>
    """


@pytest.fixture
def page(html_content):
    return Selector(html_content, adaptive=False)


# CSS Selector Tests
class TestCSSSelectors:
    def test_basic_product_selection(self, page):
        """Test selecting all product elements"""
        elements = page.css("main #products .product-list article.product")
        assert len(elements) == 3

    def test_in_stock_product_selection(self, page):
        """Test selecting in-stock products"""
        in_stock_products = page.css(
            'main #products .product-list article.product:not(:contains("Out of stock"))'
        )
        assert len(in_stock_products) == 2


# XPath Selector Tests
class TestXPathSelectors:
    def test_high_rating_reviews(self, page):
        """Test selecting reviews with high ratings"""
        reviews = page.xpath(
            '//section[@id="reviews"]//div[contains(@class, "review") and @data-rating >= 4]'
        )
        assert len(reviews) == 2

    def test_high_priced_products(self, page):
        """Test selecting products above a certain price"""
        high_priced_products = page.xpath(
            '//article[contains(@class, "product")]'
            '[number(translate(substring-after(.//span[@class="price"], "$"), ",", "")) > 15]'
        )
        assert len(high_priced_products) == 2


# Text Matching Tests
class TestTextMatching:
    def test_regex_multiple_matches(self, page):
        """Test finding multiple matches with regex"""
        stock_info = page.find_by_regex(r"In stock: \d+", first_match=False)
        assert len(stock_info) == 2

    def test_regex_first_match(self, page):
        """Test finding the first match with regex"""
        stock_info = page.find_by_regex(
            r"In stock: \d+", first_match=True, case_sensitive=True
        )
        assert stock_info.text == "In stock: 5"

    def test_partial_text_match(self, page):
        """Test finding elements with partial text match"""
        stock_info = page.find_by_text(r"In stock:", partial=True, first_match=False)
        assert len(stock_info) == 2

    def test_exact_text_match(self, page):
        """Test finding elements with exact text match"""
        out_of_stock = page.find_by_text(
            "Out of stock", partial=False, first_match=False
        )
        assert len(out_of_stock) == 1


# Similar Elements Tests
class TestSimilarElements:

    def test_finding_similar_reviews(self, page):
        """Test finding similar review elements with additional filtering"""
        first_review = page.find("div", class_="review")
        similar_high_rated_reviews = [
            review
            for review in first_review.find_similar()
            if int(review.attrib.get("data-rating", 0)) >= 4
        ]
        assert len(similar_high_rated_reviews) == 1


class TestFindByClass:
    def test_find_all_matches_multi_class_element(self, page):
        """A single class token should match elements that carry other classes too"""
        assert len(page.find_all("div", class_="stock")) == 3
        assert len(page.find_all("div", class_="hidden")) == 3
        assert page.find("div", class_="stock") is not None

    def test_find_all_matches_all_of_multiple_tokens(self, page):
        """Multiple class tokens all have to be present, regardless of order"""
        assert len(page.find_all("div", class_="hidden stock")) == 3
        assert len(page.find_all("div", class_="stock hidden")) == 3
        assert page.find_all("div", class_="hidden nonexistent") == []

    def test_find_all_keeps_filtering_on_a_blank_class(self):
        """A blank class has no names to match, so it must match `class=""` instead of being dropped"""
        blank_class = Selector('<div class="">empty</div><div class="a">a</div><div>none</div>')

        assert [element.get_all_text() for element in blank_class.find_all("div", class_="")] == ["empty"]
        assert blank_class.find_all("div", class_="   ") == []


class TestFindByEscapedAttributes:
    def test_find_all_matches_values_needing_css_escapes(self):
        """Quotes and line breaks can't appear literally inside a CSS string, so they have to be escaped"""
        page = Selector('<a title=\'say "hi"\'>quoted</a><a title="one\ntwo">broken</a>')

        assert page.find("a", title='say "hi"').get_all_text() == "quoted"
        assert page.find("a", title="one\ntwo").get_all_text() == "broken"


@pytest.mark.parametrize(
    "content",
    [
        "",
        b"",
        " \t\r\n",
        b" \t\r\n",
        b"\x00 \t\r\n\x00",
        "<!DOCTYPE html>",
        b"<!DOCTYPE html>",
        "<!-- comment -->",
        b"<!-- comment -->",
    ],
)
@pytest.mark.parametrize("keep_comments", [False, True])
def test_content_without_root_uses_empty_html(content, keep_comments):
    """Inputs with no document element should support normal selector operations."""
    url = "https://example.com/empty"
    page = Selector(content, url=url, keep_comments=keep_comments)

    assert page.tag == "html"
    assert page.html_content == "<html></html>"
    assert len(page.css("html")) == 1
    assert page.xpath("//p") == []
    assert page.get_all_text() == ""
    assert page.body == content
    assert page.url == url
    assert page._root.base_url == url


# Error Handling Tests
class TestErrorHandling:
    def test_invalid_selector_initialization(self):
        """Test various invalid Selector initializations"""
        # No arguments
        with pytest.raises(ValueError):
            _ = Selector(adaptive=False)

        with pytest.raises(TypeError):
            _ = Selector(content=1, adaptive=False)

    def test_invalid_storage(self, page, html_content):
        """Test invalid storage parameter"""
        with pytest.raises(ValueError):
            _ = Selector(html_content, storage=object, adaptive=True)

    def test_bad_selectors(self, page):
        """Test handling of invalid selectors"""
        with pytest.raises((SelectorError, SelectorSyntaxError)):
            page.css("4 ayo")

        with pytest.raises((SelectorError, SelectorSyntaxError)):
            page.xpath("4 ayo")


# Pickling and Object Representation Tests
class TestPicklingAndRepresentation:
    def test_unpickleable_objects(self, page):
        """Test that Selector objects cannot be pickled"""
        table = page.css(".product-list")[0]
        with pytest.raises(TypeError):
            pickle.dumps(table)

    def test_string_representations(self, page):
        """Test custom string representations of objects"""
        table = page.css(".product-list")[0]
        assert issubclass(type(table.__str__()), str)
        assert issubclass(type(table.__repr__()), str)
        assert issubclass(type(table.attrib.__str__()), str)
        assert issubclass(type(table.attrib.__repr__()), str)


# Navigation and Traversal Tests
class TestElementNavigation:
    def test_basic_navigation_properties(self, page):
        """Test basic navigation properties of elements"""
        table = page.css(".product-list")[0]
        assert table.path is not None
        assert table.html_content != ""
        assert table.prettify() != ""

    def test_parent_and_sibling_navigation(self, page):
        """Test parent and sibling navigation"""
        table = page.css(".product-list")[0]
        parent = table.parent
        assert parent["id"] == "products"

        parent_siblings = parent.siblings
        assert len(parent_siblings) == 1

    def test_child_navigation(self, page):
        """Test child navigation"""
        table = page.css(".product-list")[0]
        children = table.children
        assert len(children) == 3

    @pytest.mark.parametrize("method, query", [("css", "p::text"), ("xpath", "//p/text()")])
    def test_tail_text_parent(self, method: str, query: str) -> None:
        """Tail text belongs to the element containing the inline child."""
        page = Selector("<p data-sku='A'><span>$</span>19.95</p>")
        price = getattr(page, method)(query)[0]
        assert price.get() == "19.95"
        assert list(price.iterancestors()) == []
        parent = price.parent
        assert parent is not None
        assert parent.tag == "p"
        assert parent.attrib["data-sku"] == "A"

    def test_parent_for_other_node_types(self) -> None:
        """Leading text and attributes belong to their own element."""
        page = Selector("<p><span id='currency'>$</span>19.95</p>")
        for node in (page.css("span::text")[0], page.xpath("//span/@id")[0]):
            parent = node.parent
            assert parent is not None
            assert parent.attrib["id"] == "currency"

        element_parent = page.css("span")[0].parent
        assert element_parent is not None
        assert element_parent.tag == "p"
        assert page.css("html")[0].parent is None
        assert page.xpath("string(//span)")[0].parent is None

    def test_next_and_previous_navigation(self, page):
        """Test next and previous element navigation"""
        child = page.css(".product-list")[0].find({"data-id": "1"})
        next_element = child.next
        assert next_element.attrib["data-id"] == "2"

        prev_element = next_element.previous
        assert prev_element.tag == child.tag


# JSON and Attribute Tests
class TestJSONAndAttributes:
    def test_json_conversion(self, page):
        """Test converting content to JSON"""
        script_content = page.css("#page-data::text")[0].get()
        assert issubclass(type(script_content.sort()), str)
        page_data = script_content.json()
        assert page_data["totalProducts"] == 3
        assert "lastUpdated" in page_data

    def test_attribute_operations(self, page):
        """Test various attribute-related operations"""
        # Product ID extraction
        products = page.css(".product")
        product_ids = [product.attrib["data-id"] for product in products]
        assert product_ids == ["1", "2", "3"]
        assert "data-id" in products[0]

        # Review rating calculations
        reviews = page.css(".review")
        review_ratings = [int(review.attrib["data-rating"]) for review in reviews]
        assert sum(review_ratings) / len(review_ratings) == 4.5

        # Attribute searching
        key_value = list(products[0].attrib.search_values("1", partial=False))
        assert list(key_value[0].keys()) == ["data-id"]

        key_value = list(products[0].attrib.search_values("1", partial=True))
        assert list(key_value[0].keys()) == ["data-id"]

        # JSON attribute conversion
        attr_json = page.css("#products").first.attrib["schema"].json()
        assert attr_json == {"jsonable": "data"}
        assert isinstance(page.css("#products")[0].attrib.json_string, bytes)


def test_large_html_parsing():
    large_html = "<html><body>" + "".join(f'<div class="item">{i}</div>' for i in range(5000)) + "</body></html>"
    parsed = Selector(large_html, adaptive=False)
    elements = parsed.css(".item")
    assert len(elements) == 5000
    assert [element.text for element in elements] == [str(i) for i in range(5000)]


# Selector Generation Test
def test_selectors_generation(page):
    """Try to create selectors for all elements in the page"""

    def _traverse(element: Selector):
        assert isinstance(element.generate_css_selector, str)
        assert isinstance(element.generate_full_css_selector, str)
        assert isinstance(element.generate_xpath_selector, str)
        assert isinstance(element.generate_full_xpath_selector, str)
        for branch in element.children:
            _traverse(branch)

    _traverse(page)


def test_full_path_selector_no_duplicate_ids():
    """Test that full path selectors don't duplicate id segments (regression test)"""
    html = '<html><body><div id="main"><p id="target">Hello</p></div></body></html>'
    page = Selector(html)
    target = page.css("#target").first

    # CSS full path should not duplicate id selectors
    css_full = target.generate_full_css_selector
    assert css_full.count("#target") == 1, f"Duplicate #target in CSS full path: {css_full}"
    assert css_full.count("#main") == 1, f"Duplicate #main in CSS full path: {css_full}"

    # XPath full path should not duplicate id selectors
    xpath_full = target.generate_full_xpath_selector
    assert xpath_full.count("@id='target'") == 1, f"Duplicate @id='target' in XPath full path: {xpath_full}"
    assert xpath_full.count("@id='main'") == 1, f"Duplicate @id='main' in XPath full path: {xpath_full}"

    # The generated CSS selector should actually select the correct element
    result = page.css(css_full)
    assert len(result) == 1
    assert result.first.text == "Hello"

    # The generated XPath selector should also select the correct element
    result = page.xpath(xpath_full)
    assert len(result) == 1, f"XPath '{xpath_full}' selected {len(result)} elements, expected 1"
    assert result.first.text == "Hello"


def test_full_path_selector_mixed_id_and_no_id():
    """Test full path selectors with a mix of elements with and without ids"""
    html = '<html><body><div id="wrapper"><section><p>Text</p></section></div></body></html>'
    page = Selector(html)
    target = page.css("p").first

    css_full = target.generate_full_css_selector
    # p has no id, so it should appear as a tag name; div has id
    assert "#wrapper" in css_full
    assert css_full.count("#wrapper") == 1

    # Verify the selector works
    result = page.css(css_full)
    assert len(result) == 1
    assert result.first.text == "Text"


# Miscellaneous Tests


def test_regex_on_text(page):
    """Test regex operations on text"""
    element = page.css('[data-id="1"] .price')[0]
    match = element.re_first(r"[\.\d]+")
    assert match == "10.99"
    match = element.text.re(r"(\d+)", replace_entities=False)
    assert len(match) == 2


def test_xpath_expressions_returning_one_value():
    page = Selector("<div><h1>Hello <b>big</b> world</h1><ul><li>A</li><li>B</li></ul></div>")
    assert page.xpath("string(//h1)").getall() == ["Hello big world"]
    assert page.xpath("normalize-space(//li[2])").get() == "B"
    assert page.xpath("string(//nope)").getall() == [""]
    assert page.xpath("count(//li)").get() == "2.0"
    assert page.xpath("count(//nope)").get() == "0.0"
    assert page.xpath("boolean(//li)").get() == "1"
    assert page.xpath("boolean(//nope)").get() == "0"
    assert page.css("ul").xpath("count(./li)").get() == "2.0"
    assert page.css("ul")[0].xpath("string(./li[1])").get() == "A"


def test_encoding_alias_fallback():
    page = Selector("<p>한글</p>".encode("euc-kr"), encoding="euc_kr")
    assert page.encoding == "euc-kr"
    assert page.css("p::text").get() == "한글"
    assert "한글" in page.html_content
    assert "한글" in page.prettify()

    latin = Selector("<p>café</p>".encode("latin-1"), encoding="latin_1")
    assert latin.encoding == "iso8859-1"
    assert latin.css("p::text").get() == "café"
    assert "café" in latin.html_content

    ms949 = Selector("<p>한글</p>".encode("cp949"), encoding="ms949")
    assert ms949.encoding == "cp949"
    assert ms949.css("p::text").get() == "한글"

    kept = Selector("<p>日本語</p>".encode("euc-jp"), encoding="EUC-JP")
    assert kept.encoding == "EUC-JP"
    assert kept.css("p::text").get() == "日本語"

    shift_jis = Selector("<p>日本語</p>".encode("shift_jis"), encoding="Shift_JIS")
    assert shift_jis.encoding == "Shift_JIS"
    assert shift_jis.css("p::text").get() == "日本語"

    with pytest.raises(LookupError):
        Selector(b"<p>hi</p>", encoding="not-a-real-encoding")


@pytest.mark.parametrize(
    "label, codec, text, encoding",
    [
        ("gb2312", "gbk", "朱镕基 昇腾", "gb18030"),
        ("gbk", "gb18030", "朱镕基 😀", "gb18030"),
        ("Shift_JIS", "cp932", "①㈱髙島屋", "cp932"),
        ("euc-kr", "cp949", "똠방각하", "cp949"),
        ("ks_c_5601-1987", "euc-kr", "한글", "cp949"),
        ("big5", "big5hkscs", "香港嘅", "big5hkscs"),
    ],
)
def test_superset_bytes_do_not_truncate_the_document(label, codec, text, encoding):
    body = f"<html><body><h1>{text}</h1><p>after</p><a href='/next'>next</a></body></html>".encode(codec)
    page = Selector(body, encoding=label)
    assert page.css("h1::text").get() == text
    assert page.css("p::text").get() == "after"
    assert page.css("a::attr(href)").get() == "/next"
    assert page.encoding == encoding
    assert text in page.html_content
    assert text in page.prettify()


def test_undecodable_byte_costs_one_character_not_the_document():
    page = Selector("<p>Привет".encode("cp1251") + b"\x98</p><p>after</p>", encoding="windows-1251")
    assert page.css("p::text").getall() == ["Привет\ufffd", "after"]
    assert page.encoding == "windows-1251"

    ascii_page = Selector(b"<p>caf\xe9</p><p>after</p>", encoding="us-ascii")
    assert ascii_page.css("p::text").getall() == ["caf\ufffd", "after"]


def test_decodable_bytes_are_parsed_once(monkeypatch):
    parses = []

    def counting_fromstring(*args, **kwargs):
        parses.append(args[0])
        return fromstring(*args, **kwargs)

    monkeypatch.setattr("scrapling.parser.fromstring", counting_fromstring)

    gbk = Selector("<p>朱镕基</p>".encode("gbk"), encoding="gbk")
    assert len(parses) == 1
    assert gbk.encoding == "gbk"
    assert gbk.css("p::text").get() == "朱镕基"

    invalid_utf8 = Selector(b"<p>caf\xe9</p><p>after</p>", encoding="utf-8")
    assert len(parses) == 2
    assert invalid_utf8.encoding == "utf-8"
    assert invalid_utf8.css("p::text").getall() == ["caf\ufffd", "after"]

    Selector("<p>朱镕基</p><p>after</p>".encode("gbk"), encoding="gb2312")
    assert len(parses) == 4


def test_json_stays_strict_after_the_encoding_fallback():
    page = Selector('{"name": "朱镕基"}'.encode("gbk"), encoding="gb2312")
    assert page.encoding == "gb18030"
    assert page.json() == {"name": "朱镕基"}

    with pytest.raises(UnicodeDecodeError):
        Selector(b'{"a": "\xff\xff"}', encoding="gb2312").json()


def test_json_uses_selector_encoding_strictly():
    payload = '{"name": "café", "price": "10€"}'
    page = Selector(payload.encode("cp1252"), encoding="cp1252")
    assert page.json() == {"name": "café", "price": "10€"}

    latin_page = Selector('{"city": "München"}'.encode("latin-1"), encoding="latin_1")
    assert latin_page.json() == {"city": "München"}

    with pytest.raises(UnicodeDecodeError):
        Selector(b'{"\xff": 1, "\xfe": 2}', encoding="utf-8").json()


def test_json_ignores_a_leading_byte_order_mark():
    payload = '{"name": "café"}'
    assert Selector(b"\xef\xbb\xbf" + payload.encode()).json() == {"name": "café"}
    assert Selector("\ufeff" + payload).json() == {"name": "café"}
    assert TextHandler("\ufeff" + payload).json() == {"name": "café"}

    # Only a leading one is ignored
    assert TextHandler('{"name": "\ufeffcafé"}').json() == {"name": "\ufeffcafé"}
    with pytest.raises(JSONDecodeError):
        TextHandler(payload + "\ufeff").json()

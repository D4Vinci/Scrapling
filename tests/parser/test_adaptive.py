from scrapling import Selector, parser
from scrapling.core.utils._utils import _StorageTools


class TestParserAdaptive:
    def test_element_relocation(self):
        """Test relocating element after structure change"""
        original_html = """
                <div class="container">
                    <section class="products">
                        <article class="product" id="p1">
                            <h3>Product 1</h3>
                            <p class="description">Description 1</p>
                        </article>
                        <article class="product" id="p2">
                            <h3>Product 2</h3>
                            <p class="description">Description 2</p>
                        </article>
                    </section>
                </div>
                """
        changed_html = """
                <div class="new-container">
                    <div class="product-wrapper">
                        <section class="products">
                            <article class="product new-class" data-id="p1">
                                <div class="product-info">
                                    <h3>Product 1</h3>
                                    <p class="new-description">Description 1</p>
                                </div>
                            </article>
                            <article class="product new-class" data-id="p2">
                                <div class="product-info">
                                    <h3>Product 2</h3>
                                    <p class="new-description">Description 2</p>
                                </div>
                            </article>
                        </section>
                    </div>
                </div>
                """

        old_page = Selector(original_html, url="example.com", adaptive=True)
        new_page = Selector(changed_html, url="example.com", adaptive=True)

        # 'p1' was used as ID and now it's not and all the path elements have changes
        # Also at the same time testing `adaptive` vs combined selectors
        _ = old_page.css("#p1, #p2", auto_save=True)[0]
        relocated = new_page.css("#p1", adaptive=True)

        assert relocated is not None
        assert relocated[0].attrib["data-id"] == "p1"
        assert relocated[0].has_class("new-class")
        assert relocated[0].css(".new-description")[0].text == "Description 1"

    def test_relocation_auto_save_no_match_above_threshold(self):
        """Adaptive relocation with `auto_save=True` must not crash when no element
        clears the `percentage` threshold (relocate() returns an empty list)."""
        original_html = """
                <div class="container">
                    <article class="product" id="target">
                        <h3>Widget</h3>
                        <p class="desc">A widget</p>
                    </article>
                </div>
                """
        # Unrelated structure so nothing can match a high threshold
        changed_html = "<html><body><span>totally unrelated content</span></body></html>"

        old_page = Selector(original_html, url="example.com", adaptive=True)
        new_page = Selector(changed_html, url="example.com", adaptive=True)

        old_page.css("#target", identifier="target", auto_save=True)

        # Before the fix this raised `IndexError: list index out of range` because the
        # guard checked `elements is not None` but relocate() returns [] (never None).
        result = new_page.css(
            "#target", identifier="target", adaptive=True, auto_save=True, percentage=95
        )
        assert list(result) == []

    def test_comma_selector_dedup_and_document_order(self):
        html = """
        <div class="product">
            <span class="price sale">$8.00</span>
            <span class="price">$8.00</span>
            <span class="price">$10.00</span>
        </div>
        <h2>Reviews</h2>
        <p class="a b" data-x="1" data-y="2">lead<b>mid<i>deep</i></b>tail<span>end</span></p>
        <h1>Blue mug</h1>
        """
        plain = Selector(html, adaptive=False)
        adaptive = Selector(html, url="example.com", adaptive=True)

        assert adaptive.css(".price::text, .sale::text").getall() == ["$8.00", "$8.00", "$10.00"]
        assert [el.tag for el in adaptive.css("h1, h2")] == ["h2", "h1"]
        assert [el.tag for el in adaptive.find_all(["h1", "h2"])] == ["h2", "h1"]

        for selector in (
            ".price, .sale",
            ".price::text, .sale::text",
            "h1, h2",
            "p::text, b::text, i::text, span::text",
            "p::attr(data-y), p::attr(data-x), .a::attr(data-x)",
            "p::attr(data-x), p::text, p",
        ):
            assert adaptive.css(selector, auto_save=True).getall() == plain.css(selector).getall()

    def test_comma_selector_adaptive_relocation_deduplicates(self):
        old_html = """
        <section>
            <article id="p1"><h3>First</h3></article>
            <article id="p2"><h3>Second</h3></article>
        </section>
        """
        new_html = """
        <div class="wrap">
            <section>
                <article data-id="p1"><h3>First</h3></article>
                <article data-id="p2"><h3>Second</h3></article>
            </section>
        </div>
        """
        old_page = Selector(old_html, url="example.com", adaptive=True)
        new_page = Selector(new_html, url="example.com", adaptive=True)

        saved = old_page.css("#p2, #p1", auto_save=True)
        assert [el.attrib["id"] for el in saved] == ["p1", "p2"]

        relocated = new_page.css("#p1, #p2", adaptive=True)
        assert [el.attrib["data-id"] for el in relocated] == ["p1", "p2"]

        mixed = new_page.css("#p1, article[data-id='p1'], #p2", adaptive=True)
        assert [el.attrib["data-id"] for el in mixed] == ["p1", "p2"]

    def test_relocation_returns_all_best_matches_in_page_order(self):
        """All elements that share the highest score are returned in the same order as the page"""
        old_page = Selector('<ul><li class="item">Same</li></ul>', adaptive=False)
        html = """
        <p>Same</p>
        <ul><li class="item">Same</li></ul>
        <ol><li class="other item">Something else</li></ol>
        <ul><li class="item">Same</li></ul>
        <ul><li class="item">Same</li></ul>
        """
        new_page = Selector(html, adaptive=False)

        relocated = new_page.relocate(old_page.css("li")[0], selector_type=True)
        assert [el._root for el in relocated] == [el._root for el in new_page.css("ul > li")]

    def test_relocation_score_limits(self):
        """The limit of an element can't be lower than its score, or relocation would skip elements that it shouldn't"""
        html = """
        <html><head><title>Shop</title></head><body class="home  page">
            text <!-- comment --> <a href="/" id="logo"><img src="/logo.png" alt=""></a>
            <ul class="products" data-list="  "><!-- comment -->
                <li class="product sale"><a href="/p/1">First</a> <b>10 $</b></li>
                <li class="product"><a href="/p/22">Second product</a> <b> </b></li>
                <li><a>Third</a></li>
            </ul>
            <p id="about" class="">About us <span></span></p><p></p>
        </body></html>
        """
        page = Selector(html, adaptive=False)
        elements = [el._root for el in page.css("*")]
        for element in elements:
            original = _StorageTools.element_to_dict(element)
            limits = page._Selector__calculate_score_limits(original, elements[1:])
            for candidate, limit in zip(elements[1:], limits):
                score = page._Selector__calculate_similarity_score(
                    original, candidate, lambda first, second: parser.SequenceMatcher(None, first, second).ratio()
                )
                assert score <= limit
                assert score < 100 or candidate.tag == element.tag

    def test_relocation_only_compares_promising_elements(self, monkeypatch):
        """Comparing the values is slow, so it shouldn't happen for the elements that can't be the best match"""
        rows = "".join(f'<tr><td>{i}</td><td><a href="/item/{i}" class="link">Item {i}</a></td></tr>' for i in range(500))
        html = f'<div><h1 class="title">Items</h1><table>{rows}</table></div>'
        page = Selector(html, adaptive=False)
        matcher, compared = parser.SequenceMatcher, []

        def counting_matcher(*args):
            """Do the same comparison, but remember it"""
            compared.append(args)
            return matcher(*args)

        monkeypatch.setattr(parser, "SequenceMatcher", counting_matcher)
        title = page.css("h1")[0]
        assert page.relocate(title._root) == [title._root]
        assert len(compared) < 100

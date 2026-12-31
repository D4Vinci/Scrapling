from scrapling.core.custom_types import TextHandler, TextHandlers


def test_splitlines_returns_text_handlers():
    parts = TextHandler("first line\nsecond line").splitlines()
    assert isinstance(parts, TextHandlers)
    assert all(isinstance(part, TextHandler) for part in parts)
    assert parts[0].re_first(r"first") == "first"


def test_rsplit_returns_text_handlers():
    parts = TextHandler("a.b.c").rsplit(".", 1)
    assert isinstance(parts, TextHandlers)
    assert all(isinstance(part, TextHandler) for part in parts)
    assert parts.getall() == ["a.b", "c"]

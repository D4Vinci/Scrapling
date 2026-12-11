import json
import pytest

from scrapling.core._json import JSONDecodeError, dumps, loads
from scrapling.core.custom_types import AttributesHandler, TextHandler, TextHandlers
from scrapling.spiders.result import ItemList


class _IntSub(int):
    pass


class _DictSub(dict):
    pass


class _TupleSub(tuple):
    pass


class _FakeNumpy:
    __module__ = "numpy"

    def __init__(self, value):
        self._value = value

    def tolist(self):
        return self._value


class _Opaque:
    def __repr__(self) -> str:
        return "_Opaque()"


def test_dumps_and_loads_basic():
    payload = {"name": "café €", "items": [1, 2, True, None]}
    encoded = dumps(payload)
    assert isinstance(encoded, bytes)
    assert loads(encoded) == payload
    assert loads(encoded.decode()) == payload
    assert loads(bytearray(encoded)) == payload
    assert loads(memoryview(encoded)) == payload


def test_dumps_and_loads_subclasses():
    text = TextHandler('{"ok": true}')
    assert loads(text) == {"ok": True}
    assert text.json() == {"ok": True}

    payload = {
        "title": TextHandler("hello"),
        "count": _IntSub(7),
        "tags": TextHandlers([TextHandler("a"), TextHandler("b")]),
        "extra": _DictSub(k=TextHandler("v")),
        "pair": _TupleSub((1, 2)),
    }
    assert loads(dumps(payload)) == {
        "title": "hello",
        "count": 7,
        "tags": ["a", "b"],
        "extra": {"k": "v"},
        "pair": [1, 2],
    }

    attrs: AttributesHandler[TextHandler] = AttributesHandler({"id": "main", "class": "btn"})
    assert loads(attrs.json_string) == {"id": "main", "class": "btn"}


def test_dumps_sort_keys_indent_and_default():
    assert dumps({"b": 1, "a": 2}, sort_keys=True) == b'{"a":2,"b":1}'
    assert dumps([{"a": 1}], indent=True) == b'[\n  {\n    "a": 1\n  }\n]'
    assert loads(dumps({"b": _Opaque(), "a": TextHandler("x")}, sort_keys=True, default=repr)) == {
        "a": "x",
        "b": "_Opaque()",
    }


def test_dumps_numpy_and_itemlist(tmp_path):
    assert loads(dumps({"arr": _FakeNumpy([1, 2]), "val": _FakeNumpy(3.5)})) == {"arr": [1, 2], "val": 3.5}

    items = ItemList([{"title": TextHandler("item"), "tags": TextHandlers([TextHandler("t")]), "score": _FakeNumpy(9)}])
    json_path = tmp_path / "items.json"
    jsonl_path = tmp_path / "items.jsonl"
    items.to_json(json_path, indent=True)
    items.to_jsonl(jsonl_path)

    expected = [{"title": "item", "tags": ["t"], "score": 9}]
    assert json.loads(json_path.read_text(encoding="utf-8")) == expected
    assert [json.loads(line) for line in jsonl_path.read_text(encoding="utf-8").splitlines()] == expected


def test_errors():
    with pytest.raises(json.JSONDecodeError):
        loads("{invalid")
    with pytest.raises(JSONDecodeError):
        loads(b"\xff")
    with pytest.raises(json.JSONDecodeError):
        loads('"\ud800"')
    with pytest.raises(json.JSONDecodeError):
        TextHandler("not json").json()
    with pytest.raises(TypeError):
        dumps(_Opaque())
    with pytest.raises(TypeError):
        dumps({(1, 2): "a"})
    with pytest.raises(TypeError):
        dumps({_TupleSub((1, 2)): "a"})


def test_stable_value_repr_circular_fallback():
    from scrapling.spiders.request import _stable_value_repr

    circular: list = []
    circular.append(circular)
    assert _stable_value_repr(circular) == repr(circular)

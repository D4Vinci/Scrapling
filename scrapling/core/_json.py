from json import JSONDecodeError

from msgspec import DecodeError
from msgspec.json import Decoder, Encoder, encode, format as json_format

from scrapling.core._types import Any, Callable, Optional


def _enc_hook(obj: Any) -> Any:
    if type(obj).__module__.startswith("numpy") and hasattr(obj, "tolist"):
        return obj.tolist()
    if type(obj) is not str and isinstance(obj, str):
        return str(obj)
    if type(obj) is not int and isinstance(obj, int):
        return int(obj)
    if type(obj) is not list and isinstance(obj, list):
        return list(obj)
    if type(obj) is not dict and isinstance(obj, dict):
        return dict(obj)
    if type(obj) is not tuple and isinstance(obj, tuple):
        return tuple(obj)
    raise TypeError(f"Encoding objects of type {type(obj).__name__} is unsupported")


_ENCODER = Encoder(enc_hook=_enc_hook)
_SORTED_ENCODER = Encoder(enc_hook=_enc_hook, order="sorted")
_DECODER = Decoder()


def dumps(
    obj: Any,
    *,
    indent: bool = False,
    sort_keys: bool = False,
    default: Optional[Callable[[Any], Any]] = None,
) -> bytes:
    if default is None:
        raw = _SORTED_ENCODER.encode(obj) if sort_keys else _ENCODER.encode(obj)
    else:

        def _hook(item: Any) -> Any:
            try:
                return _enc_hook(item)
            except TypeError:
                return default(item)

        raw = encode(obj, enc_hook=_hook, order="sorted" if sort_keys else None)
    return json_format(raw, indent=2) if indent else raw


def loads(data: bytes | bytearray | memoryview | str) -> Any:
    try:
        return _DECODER.decode(str(data) if type(data) is not str and isinstance(data, str) else data)
    except (DecodeError, UnicodeEncodeError) as err:
        raise JSONDecodeError(str(err), data if isinstance(data, str) else "", 0) from err

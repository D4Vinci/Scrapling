"""
Functions related to files and URLs
"""

from os import getenv
from urllib.parse import unquote, urlparse

from msgspec import Struct, structs, convert, ValidationError

from scrapling.core._types import Dict, Tuple


_INTERNAL_REQUESTS = getenv("SCRAPLING_INTERNAL_REQUESTS", "1")
if _INTERNAL_REQUESTS not in ("0", "1"):
    raise ValueError("SCRAPLING_INTERNAL_REQUESTS must be 0 or 1.")


class ProxyDict(Struct):
    server: str
    username: str = ""
    password: str = ""


def construct_proxy_dict(proxy_string: str | Dict[str, str] | Tuple) -> Dict:
    """Validate a proxy and return it in the acceptable format for Playwright
    Reference: https://playwright.dev/python/docs/network#http-proxy

    :param proxy_string: A string or a dictionary representation of the proxy.
    :return:
    """
    if isinstance(proxy_string, str):
        proxy = urlparse(proxy_string)
        if proxy.scheme not in ("http", "https", "socks4", "socks5") or not proxy.hostname:
            raise ValueError("Invalid proxy string!")

        try:
            # `hostname` drops the brackets of an IPv6 address, and without them the port can't be told apart from it
            hostname = f"[{proxy.hostname}]" if ":" in proxy.hostname else proxy.hostname
            result = {
                "server": f"{proxy.scheme}://{hostname}",
                # Credentials in a URL are percent-encoded (e.g. `@` as `%40`), but Playwright expects them decoded
                "username": unquote(proxy.username or ""),
                "password": unquote(proxy.password or ""),
            }
            if proxy.port:
                result["server"] += f":{proxy.port}"
            return result
        except ValueError:
            # Urllib will say that one of the parameters above can't be casted to the correct type like `int` for port etc...
            raise ValueError("The proxy argument's string is in invalid format!")

    elif isinstance(proxy_string, dict):
        try:
            validated = convert(proxy_string, ProxyDict)
            result_dict = structs.asdict(validated)
            return result_dict
        except ValidationError as e:
            raise TypeError(f"Invalid proxy dictionary: {e}")

    raise TypeError(f"Invalid proxy string: {proxy_string}")

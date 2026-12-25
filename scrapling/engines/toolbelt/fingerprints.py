"""
Functions related to generating headers and fingerprints generally
"""

import sys
from functools import lru_cache
from importlib.util import find_spec
from pathlib import Path
from platform import system as platform_system
from random import choice, random

from scrapling.core._json import loads
from scrapling.core._types import Dict, Literal, Tuple

__OS_NAME__ = platform_system()
OSName = Literal["linux", "macos", "windows", "android", "ios"]
SUPPORTED_OPERATING_SYSTEMS: Tuple[OSName, ...] = ("windows", "macos", "linux", "android", "ios")
DESKTOP_OS: Tuple[OSName, ...] = ("linux", "macos", "windows")
MINIMUM_VERSION = 149
_FIREFOX_VERSION = 147
_EDGE_VERSION = 145

_PLATFORMS: Dict[OSName, str] = {
    "windows": '"Windows"',
    "macos": '"macOS"',
    "linux": '"Linux"',
    "android": '"Android"',
}
_GREASE_CHARS = " (:-./);=?_"
_GREASE_VERSIONS = ("8", "99", "24")
_BRAND_ORDERS = ((0, 1, 2), (0, 2, 1), (1, 0, 2), (1, 2, 0), (2, 0, 1), (2, 1, 0))
_UA_TEMPLATES: Dict[str, Dict[OSName, str]] = {
    "chrome": {
        "windows": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{v}.0.0.0 Safari/537.36",
        "macos": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{v}.0.0.0 Safari/537.36",
        "linux": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{v}.0.0.0 Safari/537.36",
        "android": "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{v}.0.0.0 Mobile Safari/537.36",
        "ios": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) CriOS/{v}.0.0.0 Mobile/15E148 Safari/604.1",
    },
    "edge": {
        "windows": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{v}.0.0.0 Safari/537.36 Edg/{v}.0.0.0",
        "macos": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{v}.0.0.0 Safari/537.36 Edg/{v}.0.0.0",
        "linux": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{v}.0.0.0 Safari/537.36 Edg/{v}.0.0.0",
        "android": "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{v}.0.0.0 Mobile Safari/537.36 EdgA/{v}.0.0.0",
        "ios": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 EdgiOS/{v}.0.0.0 Mobile/15E148 Safari/605.1.15",
    },
    "firefox": {
        "windows": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:{v}.0) Gecko/20100101 Firefox/{v}.0",
        "macos": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:{v}.0) Gecko/20100101 Firefox/{v}.0",
        "linux": "Mozilla/5.0 (X11; Linux x86_64; rv:{v}.0) Gecko/20100101 Firefox/{v}.0",
        "android": "Mozilla/5.0 (Android 15; Mobile; rv:{v}.0) Gecko/{v}.0 Firefox/{v}.0",
        "ios": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) FxiOS/{v}.0 Mobile/15E148 Safari/605.1.15",
    },
}


@lru_cache(1, typed=True)
def get_os_name() -> OSName | Tuple[OSName, ...]:
    """Get the current OS name, or all supported OS names if unknown.

    :return: Current OS name or all supported OSes otherwise
    """
    match __OS_NAME__:  # pragma: no cover
        case "Linux":
            return "android" if hasattr(sys, "getandroidapilevel") else "linux"
        case "Darwin":
            return "macos"
        case "Windows":
            return "windows"
        case "Android":
            return "android"
        case "iOS" | "iPadOS":
            return "ios"
        case _:
            return SUPPORTED_OPERATING_SYSTEMS


@lru_cache(2, typed=True)
def driven_browser_version(package: str = "patchright") -> int | None:
    """Get the Chromium major version the installed automation package drives, read from its bundled `browsers.json`.

    :param package: The automation package to inspect. Defaults to `"patchright"`
    :return: The Chromium major version, or `None` if it couldn't be determined
    """
    spec = find_spec(package)
    if spec is None or not spec.origin:
        return None
    path = Path(spec.origin).parent / "driver" / "package" / "browsers.json"
    if not path.is_file():
        return None
    try:
        browsers = loads(path.read_bytes()).get("browsers", [])
        version = next((entry["browserVersion"] for entry in browsers if entry.get("name") == "chromium"), None)
        return int(version.partition(".")[0]) if version else None
    except (ValueError, TypeError, KeyError):
        return None


def _sec_ch_ua(brand: str, version: int) -> str:
    brands = (
        f'"Not{_GREASE_CHARS[version % 11]}A{_GREASE_CHARS[(version + 1) % 11]}Brand";v="{_GREASE_VERSIONS[version % 3]}"',
        f'"Chromium";v="{version}"',
        f'"{brand}";v="{version}"',
    )
    i, j, k = _BRAND_ORDERS[version % 6]
    return f"{brands[i]}, {brands[j]}, {brands[k]}"


@lru_cache(maxsize=32)
def _build_headers(browser: str, os_name: OSName, version: int) -> Dict[str, str]:
    user_agent = _UA_TEMPLATES[browser][os_name].format(v=version)
    if os_name == "ios":
        return {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Sec-Fetch-Site": "none",
            "Accept-Encoding": "gzip, deflate, br",
            "Sec-Fetch-Mode": "navigate",
            "User-Agent": user_agent,
            "Accept-Language": "en-US,en;q=0.9",
            "Sec-Fetch-Dest": "document",
        }
    if browser == "firefox":
        return {
            "User-Agent": user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
            "Accept-Encoding": "gzip, deflate, br, zstd",
            "Upgrade-Insecure-Requests": "1",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
            "Priority": "u=0, i",
            "Te": "trailers",
        }
    brand = "Google Chrome" if browser == "chrome" else "Microsoft Edge"
    return {
        "sec-ch-ua": _sec_ch_ua(brand, version),
        "sec-ch-ua-mobile": "?1" if os_name == "android" else "?0",
        "sec-ch-ua-platform": _PLATFORMS[os_name],
        "Upgrade-Insecure-Requests": "1",
        "User-Agent": user_agent,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-User": "?1",
        "Sec-Fetch-Dest": "document",
        "Accept-Encoding": "gzip, deflate, br, zstd",
        "Accept-Language": "en-US,en;q=0.9",
    }


def generate_headers(browser_mode: bool | str = False) -> Dict[str, str]:
    """Generate real browser-like HTTP headers.

    :param browser_mode: If enabled, generate desktop Chrome headers matching the driven browser version.
    :return: A dictionary of the generated headers
    """
    detected = get_os_name()
    os_name: OSName
    if browser_mode:
        os_name = detected if isinstance(detected, str) and detected in DESKTOP_OS else choice(DESKTOP_OS)
        browser = "chrome"
        version = driven_browser_version() or MINIMUM_VERSION
    else:
        if isinstance(detected, tuple):
            os_name = choice(detected) if detected else choice(DESKTOP_OS)
        elif detected in DESKTOP_OS:
            roll = random()
            os_name = "windows" if roll < 0.68 else "macos" if roll < 0.92 else "linux"
        else:
            os_name = detected
        roll = random()
        browser = "chrome" if roll < 0.70 else "firefox" if roll < 0.85 else "edge"
        version = (
            MINIMUM_VERSION if browser == "chrome" else _FIREFOX_VERSION if browser == "firefox" else _EDGE_VERSION
        )
    return _build_headers(browser, os_name, version).copy()


__default_useragent__ = generate_headers(browser_mode=False)["User-Agent"]

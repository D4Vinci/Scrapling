from unittest.mock import Mock

import pytest

from scrapling.core._types import Any
from scrapling.engines import static
from scrapling.engines._browsers import _base, _stealth


@pytest.fixture
def allow_fixture_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    inject, inject_async = _base.inject, _base.inject_async

    async def allow_async(page: Any, **kwargs: Any) -> Any:
        return await inject_async(page, **(kwargs | {"block_private_ips": False}))

    monkeypatch.setattr(static, "validate_url", Mock(return_value=None))
    monkeypatch.setattr(_stealth, "validate_url", Mock(return_value=None))
    monkeypatch.setattr(_base, "inject", lambda page, **kwargs: inject(page, **(kwargs | {"block_private_ips": False})))
    monkeypatch.setattr(_base, "inject_async", allow_async)

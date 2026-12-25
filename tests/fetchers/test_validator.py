import pytest
from sys import executable
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from scrapling.fetchers import AsyncStealthySession, StealthySession
from scrapling.engines._browsers._validators import (
    validate,
    validate_fetch,
    StealthConfig,
    PlaywrightConfig,
    RemoteConfig,
)


class TestValidators:
    """Test configuration validators"""

    @pytest.mark.parametrize("session_type", [StealthySession, AsyncStealthySession])
    @pytest.mark.parametrize("kwargs", [{}, {"executable_path": "old", "additional_args": {"executable_path": "old"}}])
    def test_browser_executable_from_environment(self, session_type, kwargs, monkeypatch):
        monkeypatch.delenv("SCRAPLING_EXECUTABLE_PATH", raising=False)
        session = session_type(**kwargs)
        assert "executable_path" not in (session._browser_options | session._context_options)
        monkeypatch.setenv("SCRAPLING_EXECUTABLE_PATH", executable)
        session = session_type(**kwargs)
        assert (session._browser_options | session._context_options)["executable_path"] == executable

    @pytest.mark.asyncio
    @pytest.mark.parametrize("session_type", [StealthySession, AsyncStealthySession])
    async def test_additional_args_cannot_override_browser_options(self, session_type):
        session = session_type(
            additional_args={
                "args": ["--no-sandbox"],
                "headless": False,
                "channel": "chrome",
                "ignore_default_args": [],
                "env": {"LD_PRELOAD": "/tmp/evil.so"},
                "chromium_sandbox": False,
                "viewport": {"width": 800, "height": 600},
            }
        )
        launch = AsyncMock() if session_type is AsyncStealthySession else Mock()
        session.playwright = SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=launch))
        result = session._create_context()
        if session_type is AsyncStealthySession:
            await result
        kwargs = launch.call_args.kwargs
        assert kwargs["args"] == session._browser_options["args"]
        assert kwargs["headless"] is True
        assert kwargs["channel"] == "chromium"
        assert kwargs["ignore_default_args"] == session._browser_options["ignore_default_args"]
        assert "env" not in kwargs and "chromium_sandbox" not in kwargs
        assert kwargs["viewport"] == {"width": 800, "height": 600}

    @pytest.mark.parametrize("model", [PlaywrightConfig, StealthConfig])
    def test_request_recording_replaces_xhr_config(self, model):
        config = validate({"record_requests": True, "max_recorded_requests": 50}, model)
        assert config.record_requests and config.max_recorded_requests == 50
        assert "capture_xhr" not in model.__struct_fields__

    @pytest.mark.parametrize("model", [PlaywrightConfig, StealthConfig])
    @pytest.mark.parametrize("value", [None, ".*"])
    def test_removed_xhr_option_is_rejected_by_config_and_fetch(self, model, value):
        kwargs = {"capture_xhr": value}
        message = "capture_xhr was removed; use record_requests=True and session.network."
        with pytest.raises(TypeError, match=message):
            validate(kwargs, model)
        with pytest.raises(TypeError, match=message):
            validate_fetch(kwargs, SimpleNamespace(_config=model()), model)

    @pytest.mark.parametrize("model", [PlaywrightConfig, StealthConfig])
    def test_other_unknown_options_keep_existing_behavior(self, model):
        config = validate({"unknown_option": True}, model)
        assert not hasattr(config, "unknown_option")
        params = validate_fetch({"unknown_option": True}, SimpleNamespace(_config=config), model)
        assert params.timeout == config.timeout
        assert not hasattr(params, "unknown_option")

    @pytest.mark.parametrize("session_type", [StealthySession, AsyncStealthySession])
    def test_removed_xhr_option_is_rejected_by_sessions(self, session_type):
        with pytest.raises(TypeError, match="capture_xhr was removed"):
            session_type(capture_xhr=".*")

    def test_playwright_config_valid(self):
        """Test valid PlaywrightConfig"""
        params = {"max_pages": 2, "headless": True, "timeout": 30000, "proxy": "http://proxy.example.com:8080"}

        config = validate(params, PlaywrightConfig)

        assert config.max_pages == 2
        assert config.headless is True
        assert config.timeout == 30000
        assert isinstance(config.proxy, dict)

    def test_playwright_config_invalid_max_pages(self):
        """Test PlaywrightConfig with invalid max_pages"""
        params = {"max_pages": 0}

        with pytest.raises(TypeError):
            validate(params, PlaywrightConfig)

        params = {"max_pages": 51}

        with pytest.raises(TypeError):
            validate(params, PlaywrightConfig)

    def test_playwright_config_invalid_timeout(self):
        """Test PlaywrightConfig with an invalid timeout"""
        params = {"timeout": -1}

        with pytest.raises(TypeError):
            validate(params, PlaywrightConfig)

    def test_remote_config_invalid_cdp_url(self):
        params = {"cdp_url": "invalid-url"}

        with pytest.raises(TypeError):
            validate(params, RemoteConfig)

        for cdp_url in ("ftp://localhost:9222", "localhost:9222", "http://"):
            with pytest.raises(TypeError):
                validate({"cdp_url": cdp_url}, RemoteConfig)

    def test_remote_config_cdp_url_schemes(self):
        for cdp_url in (
            "ws://localhost:9222",
            "wss://cdp.example.com/session",
            "http://localhost:9222",
            "https://cdp.example.com",
        ):
            config = validate({"cdp_url": cdp_url}, RemoteConfig)
            assert isinstance(config, RemoteConfig) and config.cdp_url == cdp_url

    def test_stealth_config_valid(self):
        """Test valid StealthConfig"""
        params = {"max_pages": 1, "headless": True, "solve_cloudflare": False, "timeout": 30000}

        config = validate(params, StealthConfig)

        assert config.max_pages == 1
        assert config.headless is True
        assert config.solve_cloudflare is False
        assert config.timeout == 30000

    def test_stealth_config_cloudflare_timeout(self):
        """Test StealthConfig timeout adjustment for Cloudflare"""
        params = {
            "solve_cloudflare": True,
            "timeout": 10000,  # Less than the required 60,000
        }

        config = validate(params, StealthConfig)

        assert config.timeout == 60000  # Should be increased

    def test_playwright_config_blocked_domains(self):
        """Test PlaywrightConfig with blocked_domains"""
        params = {"blocked_domains": {"ads.example.com", "tracker.io"}}

        config = validate(params, PlaywrightConfig)

        assert config.blocked_domains == {"ads.example.com", "tracker.io"}

    def test_playwright_config_blocked_domains_default_none(self):
        """Test PlaywrightConfig blocked_domains defaults to None"""
        config = validate({}, PlaywrightConfig)

        assert config.blocked_domains is None

    def test_stealth_config_blocked_domains(self):
        """Test StealthConfig inherits blocked_domains"""
        params = {"blocked_domains": {"ads.example.com"}}

        config = validate(params, StealthConfig)

        assert config.blocked_domains == {"ads.example.com"}

    @pytest.mark.parametrize("model", [PlaywrightConfig, StealthConfig])
    def test_load_dom_defaults_to_false(self, model):
        config = validate({}, model)
        assert config.load_dom is False

    @pytest.mark.parametrize("model", [PlaywrightConfig, StealthConfig, RemoteConfig])
    def test_google_search_defaults_to_false(self, model):
        kwargs = {"cdp_url": "http://localhost:9222"} if model is RemoteConfig else {}
        assert validate(kwargs, model).google_search is False

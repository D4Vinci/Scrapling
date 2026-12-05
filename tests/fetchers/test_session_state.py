from json import JSONDecodeError, loads
from inspect import isawaitable
from os import environ
from pathlib import Path
from subprocess import run
from sys import executable
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from scrapling.core._types import Any
from scrapling.engines._browsers import _base
from scrapling.engines.toolbelt.proxy_rotation import ProxyRotator
from scrapling.fetchers import AsyncRemoteSession, AsyncStealthySession, RemoteSession, StealthySession


URL = "http://state.test/"
HTML = '<!DOCTYPE html><html><head><link rel="icon" href="data:,"></head><body>ready</body></html>'
STATE_ERROR = "Session state requires a started browser session without proxy rotation"
WRITE_STATE = """async value => {
    document.cookie = `login=${value}; Path=/; SameSite=Lax`;
    localStorage.setItem('login', value);
    sessionStorage.setItem('temporary', value);
    await new Promise((resolve, reject) => {
        const request = indexedDB.open('auth', 1);
        request.onupgradeneeded = () => request.result.createObjectStore('tokens', {keyPath: 'id'});
        request.onerror = () => reject(request.error);
        request.onsuccess = () => {
            const database = request.result;
            const transaction = database.transaction('tokens', 'readwrite');
            transaction.objectStore('tokens').put({id: 1, value});
            transaction.oncomplete = () => { database.close(); resolve(); };
            transaction.onerror = () => reject(transaction.error);
        };
    });
    if (value !== 'saved') {
        document.cookie = 'stale=true; Path=/; SameSite=Lax';
        localStorage.setItem('stale', 'true');
        await new Promise((resolve, reject) => {
            const request = indexedDB.open('stale', 1);
            request.onerror = () => reject(request.error);
            request.onsuccess = () => { request.result.close(); resolve(); };
        });
    }
}"""
READ_STATE = """async () => {
    const value = await new Promise((resolve, reject) => {
        const request = indexedDB.open('auth', 1);
        request.onerror = () => reject(request.error);
        request.onsuccess = () => {
            const database = request.result;
            const transaction = database.transaction('tokens');
            const record = transaction.objectStore('tokens').get(1);
            record.onsuccess = () => resolve(record.result);
            record.onerror = () => reject(record.error);
            transaction.oncomplete = () => database.close();
        };
    });
    return {
        cookies: document.cookie,
        localStorage: {...localStorage},
        indexedDB: value,
        databases: (await indexedDB.databases()).map(database => database.name).sort()
    };
}"""
SAVED_STATE = {
    "cookies": "login=saved",
    "localStorage": {"login": "saved"},
    "indexedDB": {"id": 1, "value": "saved"},
    "databases": ["auth"],
}


def _options(**kwargs: Any) -> dict[str, Any]:
    return {"google_search": False, "retries": 1, **kwargs}


def _check_json(path: Path, native_state: dict[str, Any]) -> None:
    state = loads(path.read_text())
    assert state == native_state
    assert [(cookie["name"], cookie["value"]) for cookie in state["cookies"]] == [("login", "saved")]
    assert len(state["origins"]) == 1
    origin = state["origins"][0]
    assert origin["origin"] == URL.rstrip("/")
    assert origin["localStorage"] == [{"name": "login", "value": "saved"}]
    assert origin["indexedDB"][0]["name"] == "auth"
    assert "sessionStorage" not in origin


@pytest.fixture
def state_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    folder = tmp_path / "states"
    folder.mkdir()
    monkeypatch.setattr(_base, "_STATE_DIR", folder)
    return folder


@pytest.fixture(params=[False, True], ids=["default", "configured"])
def round_trip_dir(request: pytest.FixtureRequest, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / ("nested/states" if request.param else ".scrapling_sessions")
    monkeypatch.setattr(_base, "_STATE_DIR", folder)
    return folder


@pytest.fixture(params=[StealthySession, AsyncStealthySession, RemoteSession, AsyncRemoteSession])
def state_session(request: pytest.FixtureRequest) -> Any:
    session_type = request.param
    session = (
        session_type("http://127.0.0.1:9222")
        if issubclass(session_type, (RemoteSession, AsyncRemoteSession))
        else session_type()
    )
    mock = AsyncMock if isinstance(session, AsyncStealthySession) else Mock
    session.context = SimpleNamespace(storage_state=mock(), set_storage_state=mock())
    session._is_alive = True
    return session


async def _call_state(session: Any, operation: str, path: str | Path) -> None:
    result = getattr(session, f"{operation}_state")(path)
    if isawaitable(result):
        await result


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["save", "load"])
@pytest.mark.parametrize("name", ["state.json", "STATE.JSON", "my state.json", "..state.json", Path("state.json")])
async def test_state_file_names(
    state_session: Any, operation: str, name: str | Path, state_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(state_dir.parent)
    await _call_state(state_session, operation, name)
    method = state_session.context.storage_state if operation == "save" else state_session.context.set_storage_state
    if operation == "save":
        method.assert_called_once_with(path=(state_dir / name).resolve(), indexed_db=True)
    else:
        method.assert_called_once_with((state_dir / name).resolve())
    if isinstance(method, AsyncMock):
        method.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["save", "load"])
@pytest.mark.parametrize("folder_name", [".scrapling_sessions", "nested/states"])
async def test_state_creates_directory(
    state_session: Any, operation: str, folder_name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / folder_name
    monkeypatch.setattr(_base, "_STATE_DIR", folder)
    assert not folder.exists()
    await _call_state(state_session, operation, Path("state.json"))
    assert folder.is_dir()
    if operation == "save":
        state_session.context.storage_state.assert_called_once_with(path=folder / "state.json", indexed_db=True)
    else:
        state_session.context.set_storage_state.assert_called_once_with(folder / "state.json")
    if folder_name != ".scrapling_sessions":
        assert not (tmp_path / ".scrapling_sessions").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["save", "load"])
async def test_state_directory_cannot_be_a_file(
    state_session: Any, operation: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "file"
    path.write_text("unchanged")
    monkeypatch.setattr(_base, "_STATE_DIR", path)
    with pytest.raises(FileExistsError):
        await _call_state(state_session, operation, "state.json")
    assert path.read_text() == "unchanged"
    state_session.context.storage_state.assert_not_called()
    state_session.context.set_storage_state.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["save", "load"])
@pytest.mark.parametrize(
    "name",
    [
        "../outside.json",
        "nested/state.json",
        "nested/../state.json",
        "./state.json",
        "state.json/",
        "absolute",
        "absolute-string",
        ".",
        "..",
        "",
        ".env",
        "state.json.txt",
        Path("nested/state.json"),
    ],
)
async def test_state_rejects_paths(state_session: Any, operation: str, name: str | Path, state_dir: Path) -> None:
    if name in ("absolute", "absolute-string"):
        name = state_dir / "state.json" if name == "absolute" else str(state_dir / "state.json")
    with pytest.raises(ValueError):
        await _call_state(state_session, operation, name)
    state_session.context.storage_state.assert_not_called()
    state_session.context.set_storage_state.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["save", "load"])
@pytest.mark.parametrize(
    "name, target, allowed",
    [
        ("state.json", "inside.json", True),
        ("state.json", "../outside.json", False),
        ("state.json", ".env", False),
        ("state.txt", "inside.json", False),
        ("linked/outside.json", "../outside.json", False),
    ],
)
async def test_state_symlinks(
    state_session: Any, operation: str, name: str, target: str, allowed: bool, state_dir: Path
) -> None:
    destination = (state_dir / target).resolve()
    destination.write_text("unchanged")
    link = state_dir / name
    try:
        if link.parent == state_dir:
            link.symlink_to(destination)
        else:
            link.parent.symlink_to(destination.parent, target_is_directory=True)
    except OSError:
        pytest.skip("File symlinks are unavailable")
    if allowed:
        await _call_state(state_session, operation, name)
        if operation == "save":
            state_session.context.storage_state.assert_called_once_with(path=destination, indexed_db=True)
        else:
            state_session.context.set_storage_state.assert_called_once_with(destination)
    else:
        with pytest.raises(ValueError):
            await _call_state(state_session, operation, name)
        state_session.context.storage_state.assert_not_called()
        state_session.context.set_storage_state.assert_not_called()
    assert destination.read_text() == "unchanged"


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["save", "load"])
async def test_state_keeps_startup_directory(
    state_session: Any, operation: str, state_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SCRAPLING_STATE_DIR", str(state_dir.parent))
    monkeypatch.chdir(state_dir.parent)
    await _call_state(state_session, operation, "state.json")
    if operation == "save":
        state_session.context.storage_state.assert_called_once_with(path=state_dir / "state.json", indexed_db=True)
    else:
        state_session.context.set_storage_state.assert_called_once_with(state_dir / "state.json")


@pytest.mark.parametrize("setting", [None, "", "relative", "absolute"])
def test_state_directory_selected_once_at_import(setting: str | None, tmp_path: Path) -> None:
    repo = Path(__file__).resolve().parents[2]
    environment = {**environ, "PYTHONPATH": str(repo)}
    environment.pop("SCRAPLING_STATE_DIR", None)
    folder = tmp_path / ".scrapling_sessions"
    if setting is not None:
        folder = tmp_path / "chosen" if setting else folder
        environment["SCRAPLING_STATE_DIR"] = str(folder) if setting == "absolute" else "chosen" if setting else ""
    program = """
from json import dumps
from os import chdir, environ, getenv
from pathlib import Path
from sys import argv
from types import SimpleNamespace
from unittest.mock import Mock, patch

with patch("os.getenv", wraps=getenv) as lookup:
    from scrapling.engines._browsers import _base
    from scrapling.fetchers import StealthySession
    session = StealthySession()
    session._is_alive = True
    session.context = SimpleNamespace(storage_state=Mock(), set_storage_state=Mock())
    later = Path(argv[1])
    later.mkdir()
    chdir(later)
    environ["SCRAPLING_STATE_DIR"] = str(later / "redirected")
    session.save_state("state.json")
    session.load_state(Path("state.json"))
    print(dumps({
        "saved": str(session.context.storage_state.call_args.kwargs["path"]),
        "loaded": str(session.context.set_storage_state.call_args.args[0]),
        "reads": sum(call.args[0] == "SCRAPLING_STATE_DIR" for call in lookup.call_args_list),
        "source": _base.__file__,
    }))
"""
    result = run(
        [executable, "-c", program, str(tmp_path / "later")],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert loads(result.stdout) == {
        "saved": str(folder / "state.json"),
        "loaded": str(folder / "state.json"),
        "reads": 1,
        "source": str(repo / "scrapling/engines/_browsers/_base.py"),
    }
    assert folder.is_dir() and not (tmp_path / "later/redirected").exists()


@pytest.mark.browser
@pytest.mark.parametrize("session_type", [StealthySession])
def test_sync_state_round_trip(session_type: Any, round_trip_dir: Path) -> None:
    path, native_path = round_trip_dir / "state.json", round_trip_dir / "native.json"
    assert not round_trip_dir.exists()
    with session_type(**_options()) as source:
        source.context.route("http://state.test/**", lambda route: route.fulfill(body=HTML, content_type="text/html"))
        source.fetch(URL)
        source.page_pool.pages[0].page.evaluate(WRITE_STATE, "saved")
        assert source.save_state(Path(path.name)) is None
        _check_json(path, source.context.storage_state(path=native_path, indexed_db=True))
    for method in (source.save_state, source.load_state):
        with pytest.raises(RuntimeError, match=STATE_ERROR):
            method(path)
    with session_type(**_options()) as restored:
        restored.context.route("http://state.test/**", lambda route: route.fulfill(body=HTML, content_type="text/html"))
        assert restored.load_state(path.name) is None
        restored.fetch(URL)
        page = restored.page_pool.pages[0].page
        assert page.evaluate(READ_STATE) == SAVED_STATE
        assert page.evaluate("sessionStorage.length") == 0
        page.evaluate(WRITE_STATE, "changed")
        changed = page.evaluate(READ_STATE)
        assert changed["indexedDB"]["value"] == "changed" and changed["databases"] == ["auth", "stale"]
        assert "stale" in changed["cookies"] and "stale" in changed["localStorage"]
        restored.load_state(Path(native_path.name))
        assert page.url == URL and not page.is_closed()
        assert page.evaluate("sessionStorage.getItem('temporary')") == "changed"
        restored.fetch(URL)
        assert page.evaluate(READ_STATE) == SAVED_STATE
        assert restored.save_state(path.name) is None
        _check_json(path, loads(native_path.read_text()))


@pytest.mark.browser
@pytest.mark.asyncio
@pytest.mark.parametrize("session_type", [AsyncStealthySession])
async def test_async_state_round_trip(session_type: Any, round_trip_dir: Path) -> None:
    async def route_page(route: Any) -> None:
        await route.fulfill(body=HTML, content_type="text/html")

    path, native_path = round_trip_dir / "state.json", round_trip_dir / "native.json"
    assert not round_trip_dir.exists()
    async with session_type(**_options()) as source:
        await source.context.route("http://state.test/**", route_page)
        await source.fetch(URL)
        await source.page_pool.pages[0].page.evaluate(WRITE_STATE, "saved")
        assert await source.save_state(Path(path.name)) is None
        _check_json(path, await source.context.storage_state(path=native_path, indexed_db=True))
    for method in (source.save_state, source.load_state):
        with pytest.raises(RuntimeError, match=STATE_ERROR):
            await method(path)
    async with session_type(**_options()) as restored:
        await restored.context.route("http://state.test/**", route_page)
        assert await restored.load_state(path.name) is None
        await restored.fetch(URL)
        page = restored.page_pool.pages[0].page
        assert await page.evaluate(READ_STATE) == SAVED_STATE
        assert await page.evaluate("sessionStorage.length") == 0
        await page.evaluate(WRITE_STATE, "changed")
        changed = await page.evaluate(READ_STATE)
        assert changed["indexedDB"]["value"] == "changed" and changed["databases"] == ["auth", "stale"]
        assert "stale" in changed["cookies"] and "stale" in changed["localStorage"]
        await restored.load_state(Path(native_path.name))
        assert page.url == URL and not page.is_closed()
        assert await page.evaluate("sessionStorage.getItem('temporary')") == "changed"
        await restored.fetch(URL)
        assert await page.evaluate(READ_STATE) == SAVED_STATE
        assert await restored.save_state(path.name) is None
        _check_json(path, loads(native_path.read_text()))


@pytest.mark.browser
@pytest.mark.parametrize("session_type", [StealthySession])
def test_sync_state_file_errors(session_type: Any, state_dir: Path) -> None:
    invalid = state_dir / "invalid.json"
    invalid.write_text("{")
    (state_dir / "directory.json").mkdir()
    with session_type(**_options()) as session:
        session.context.add_cookies([{"name": "kept", "value": "true", "url": URL}])
        for path, error in (("missing.json", FileNotFoundError), (invalid.name, JSONDecodeError)):
            with pytest.raises(error):
                session.load_state(path)
        assert [(cookie["name"], cookie["value"]) for cookie in session.context.cookies()] == [("kept", "true")]
        with pytest.raises(ValueError, match="file name"):
            session.save_state("missing/state.json")
        with pytest.raises(IsADirectoryError):
            session.save_state("directory.json")
        with pytest.raises(ValueError, match=".json extension"):
            session.save_state("")


@pytest.mark.browser
@pytest.mark.asyncio
@pytest.mark.parametrize("session_type", [AsyncStealthySession])
async def test_async_state_file_errors(session_type: Any, state_dir: Path) -> None:
    invalid = state_dir / "invalid.json"
    invalid.write_text("{")
    (state_dir / "directory.json").mkdir()
    async with session_type(**_options()) as session:
        await session.context.add_cookies([{"name": "kept", "value": "true", "url": URL}])
        for path, error in (("missing.json", FileNotFoundError), (invalid.name, JSONDecodeError)):
            with pytest.raises(error):
                await session.load_state(path)
        assert [(cookie["name"], cookie["value"]) for cookie in await session.context.cookies()] == [("kept", "true")]
        with pytest.raises(ValueError, match="file name"):
            await session.save_state("missing/state.json")
        with pytest.raises(IsADirectoryError):
            await session.save_state("directory.json")
        with pytest.raises(ValueError, match=".json extension"):
            await session.save_state("")


@pytest.mark.parametrize("session_type", [StealthySession])
def test_sync_state_before_start(session_type: Any, tmp_path: Path) -> None:
    session = session_type(**_options())
    for method in (session.save_state, session.load_state):
        with pytest.raises(RuntimeError, match=STATE_ERROR):
            method(tmp_path / "state.json")


@pytest.mark.asyncio
@pytest.mark.parametrize("session_type", [AsyncStealthySession])
async def test_async_state_before_start(session_type: Any, tmp_path: Path) -> None:
    session = session_type(**_options())
    for method in (session.save_state, session.load_state):
        with pytest.raises(RuntimeError, match=STATE_ERROR):
            await method(tmp_path / "state.json")


@pytest.mark.browser
@pytest.mark.parametrize("session_type", [StealthySession])
def test_sync_state_with_proxy_rotation(session_type: Any, tmp_path: Path) -> None:
    with session_type(**_options(proxy_rotator=ProxyRotator(["http://127.0.0.1:1"]))) as session:
        for method in (session.save_state, session.load_state):
            with pytest.raises(RuntimeError, match=STATE_ERROR):
                method(tmp_path / "state.json")


@pytest.mark.browser
@pytest.mark.asyncio
@pytest.mark.parametrize("session_type", [AsyncStealthySession])
async def test_async_state_with_proxy_rotation(session_type: Any, tmp_path: Path) -> None:
    async with session_type(**_options(proxy_rotator=ProxyRotator(["http://127.0.0.1:1"]))) as session:
        for method in (session.save_state, session.load_state):
            with pytest.raises(RuntimeError, match=STATE_ERROR):
                await method(tmp_path / "state.json")

"""Service ownership during quiet periods, concurrent probes and first publication."""

import asyncio
import sqlite3
from threading import Event

import pytest
from signal_arcade.api import create_app
from signal_arcade.diagnostics_store import DiagnosticsReadError, DiagnosticsStore, read_page
from starlette.websockets import WebSocket


def endpoint(app, path):
    return next(route.endpoint for route in app.routes if getattr(route, "path", None) == path)


def test_idle_socket_disconnect_and_cancel_release_subscriptions(settings):
    app = create_app(settings)
    engine = app.state.orchestrator
    bus = engine.bus

    async def connection(mode):
        incoming = asyncio.Queue()
        sent = asyncio.Queue()
        incoming.put_nowait({"type": "websocket.connect"})

        async def send(message):
            sent.put_nowait(message)
            if mode == "blocked_send" and message["type"] == "websocket.send":
                await asyncio.Event().wait()

        socket = WebSocket(
            {
                "type": "websocket",
                "scheme": "ws",
                "path": "/ws",
                "headers": [],
                "query_string": b"",
                "server": ("localhost", 80),
            },
            incoming.get,
            send,
        )
        task = asyncio.create_task(endpoint(app, "/ws")(socket))
        try:
            async with asyncio.timeout(1):
                assert (await sent.get())["type"] == "websocket.accept"
                # Let the forwarding task enter subscribe after the accept frame.
                await asyncio.sleep(0)
                assert len(bus._subscribers) == 1
                if mode in {"blocked_send", "reconnect"}:
                    await bus.publish({"type": "test"})
                    assert (await sent.get())["type"] == "websocket.send"
                if mode == "cancel":
                    task.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await task
                else:
                    incoming.put_nowait({"type": "websocket.disconnect", "code": 1000})
                    await task
                assert not bus._subscribers
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def exercise():
        for mode in ("idle", "blocked_send", "cancel", "reconnect"):
            await connection(mode)

    try:
        asyncio.run(exercise())
    finally:
        engine.database.close()


def test_stalled_health_worker_is_bounded_across_disconnects(settings, monkeypatch):
    app = create_app(settings)
    engine = app.state.orchestrator
    release, entered = Event(), Event()
    calls = []

    def delayed():
        calls.append(1)
        entered.set()
        return release.wait(3)

    monkeypatch.setattr(engine.database, "health_check", delayed)

    async def exercise():
        health = endpoint(app, "/api/v1/health")
        first = asyncio.create_task(health())
        try:
            assert await asyncio.to_thread(entered.wait, 1)
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            results = await asyncio.gather(*(health() for _ in range(10)))
            assert not any(result["database_ok"] for result in results)
            assert len(calls) == 1
        finally:
            release.set()

    try:
        asyncio.run(exercise())
        assert asyncio.run(endpoint(app, "/api/v1/health")())["database_ok"]
        assert len(calls) == 2
    finally:
        engine.database.close()


def test_interrupted_schema_creation_is_atomic_and_retryable(tmp_path, monkeypatch):
    connect = sqlite3.connect

    class Interrupted(sqlite3.Connection):
        def executescript(self, sql):
            self.set_authorizer(
                lambda action, name, *_: (
                    sqlite3.SQLITE_DENY
                    if action == sqlite3.SQLITE_CREATE_TABLE and name == "events"
                    else sqlite3.SQLITE_OK
                )
            )
            return super().executescript(sql)

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", lambda *a, **kw: connect(*a, **kw, factory=Interrupted))
        with pytest.raises(sqlite3.DatabaseError):
            DiagnosticsStore(tmp_path)
    with pytest.raises(DiagnosticsReadError, match="diagnostics_initializing"):
        read_page(tmp_path, tier=0, require_existing=True)
    store = DiagnosticsStore(tmp_path)
    try:
        assert read_page(tmp_path, tier=0, require_existing=True) == []
    finally:
        store.close()


def test_reader_during_first_schema_commit_and_foreign_unversioned_tables(tmp_path):
    path = tmp_path / "history.sqlite3"
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("CREATE TABLE unrelated (x)")
        with pytest.raises(DiagnosticsReadError, match="diagnostics_initializing"):
            read_page(tmp_path, tier=0, require_existing=True)
        connection.commit()
        with pytest.raises(DiagnosticsReadError, match="diagnostics_schema_unsupported"):
            read_page(tmp_path, tier=0, require_existing=True)
        with pytest.raises(ValueError, match="unsupported_schema"):
            DiagnosticsStore(tmp_path)
    finally:
        connection.close()

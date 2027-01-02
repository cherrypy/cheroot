"""Tests for :py:class:`cheroot.server.HTTPServer` start/stop life cycle."""

from __future__ import annotations

import contextlib
import threading

from cheroot.server import Gateway, HTTPServer
from cheroot.testing import ANY_INTERFACE_IPV4, EPHEMERAL_PORT
from cheroot.workers.threadpool import ThreadPool


_JOIN_TIMEOUT = 2
_WAIT_TIMEOUT = 5


class _SlowBindServer(HTTPServer):
    """Server that pauses inside ``_bind_server_socket()`` until signaled."""

    def __init__(
        self,
        bind_entered: threading.Event,
        allow_bind: threading.Event,
    ) -> None:
        """Initialize server with synchronization events.

        :param bind_entered: Event signaled when binding starts.
        :param allow_bind: Event waited on before completing socket binding.
        """
        super().__init__(
            bind_addr=(ANY_INTERFACE_IPV4, EPHEMERAL_PORT),
            gateway=Gateway,
            minthreads=1,
        )
        self.shutdown_timeout = 0
        self._bind_entered = bind_entered
        self._allow_bind = allow_bind

    def _bind_server_socket(self) -> None:
        """Pause before delegating socket creation to the base class."""
        self._bind_entered.set()
        self._allow_bind.wait(timeout=_WAIT_TIMEOUT)
        super()._bind_server_socket()


class _StoppingThreadPool(ThreadPool):
    """Thread pool that stops its server once worker startup finishes."""

    def start(self) -> None:
        """Start workers and immediately request server shutdown."""
        super().start()
        self.server.stop()


def _ensure_stopped(
    server: HTTPServer,
    thread: threading.Thread,
) -> None:
    """Stop the server and join its thread if still running.

    :param server: Server instance under test.
    :param thread: Background thread running the server.
    """
    if thread.is_alive():
        server.ready = True
        server.stop()
        thread.join(timeout=_JOIN_TIMEOUT)


def _start_and_stop_during_bind(
    server: _SlowBindServer,
    bind_entered: threading.Event,
    allow_bind: threading.Event,
) -> None:
    """Start server in a thread and call ``stop()`` during socket binding.

    :param server: Server instance paused during socket binding.
    :param bind_entered: Event signaled when binding starts.
    :param allow_bind: Event released after ``stop()`` is called.
    """
    serve_thread = threading.Thread(target=server.start, daemon=True)
    with contextlib.ExitStack() as stack:
        stack.callback(_ensure_stopped, server, serve_thread)
        stack.callback(allow_bind.set)
        serve_thread.start()
        assert bind_entered.wait(timeout=_WAIT_TIMEOUT)
        server.stop()
        allow_bind.set()
        serve_thread.join(timeout=_JOIN_TIMEOUT)
        assert not serve_thread.is_alive()


def test_stop_during_prepare_prevents_serve() -> None:
    """Stop called during prepare() prevents serve() from running."""
    bind_entered = threading.Event()
    allow_bind = threading.Event()
    server = _SlowBindServer(bind_entered, allow_bind)

    _start_and_stop_during_bind(server, bind_entered, allow_bind)

    assert not server.ready
    assert server.stats['Threads'](server.stats) == 0
    assert server.socket is None


def test_stop_after_worker_start_skips_serve() -> None:
    """Stop called late in prepare() tears down and skips serve()."""
    server = HTTPServer(
        bind_addr=(ANY_INTERFACE_IPV4, EPHEMERAL_PORT),
        gateway=Gateway,
        minthreads=1,
    )
    server.shutdown_timeout = 0
    server.requests = _StoppingThreadPool(server, min=1)
    serve_thread = threading.Thread(target=server.start, daemon=True)

    with contextlib.ExitStack() as stack:
        stack.callback(_ensure_stopped, server, serve_thread)
        serve_thread.start()

        serve_thread.join(timeout=_JOIN_TIMEOUT)
        assert not serve_thread.is_alive()
        assert not server.ready
        assert server.stats['Threads'](server.stats) == 0
        assert server.socket is None


def test_restart_after_stop_during_prepare() -> None:
    """Server can prepare and stop cleanly after an aborted prepare()."""
    bind_entered = threading.Event()
    allow_bind = threading.Event()
    server = _SlowBindServer(bind_entered, allow_bind)

    _start_and_stop_during_bind(server, bind_entered, allow_bind)

    server.stop()
    server.bind_addr = (ANY_INTERFACE_IPV4, EPHEMERAL_PORT)
    server.prepare()
    assert server.ready
    server.stop()
    assert not server.ready

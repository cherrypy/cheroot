"""Tests for :py:mod:`cheroot.workers.threadpool`."""

from __future__ import annotations

import contextlib
import functools

from cheroot.server import Gateway, HTTPServer
from cheroot.testing import ANY_INTERFACE_IPV4, EPHEMERAL_PORT
from cheroot.workers import threadpool as threadpool_mod
from cheroot.workers.threadpool import ThreadPool, WorkerThread


_CLOCK_TICKS = (100.0, 100.01, 101.0)
_EXPECTED_WORKERS = 2
_STOP_TIMEOUT = 0.05
_WAIT_TIMEOUT = 2


class _FakeClock:
    """Deterministic clock advancing past the stop deadline after one read."""

    def __init__(self, timestamps: tuple[float, ...]) -> None:
        """Initialize clock with a sequence of timestamps.

        :param timestamps: Ordered float timestamps returned by calls.
        """
        self._timestamps = iter(timestamps)
        self._last = timestamps[-1]

    def __call__(self) -> float:
        """Return the next timestamp, repeating the final value once spent.

        :returns: Current simulated timestamp in seconds.
        """
        self._last = next(self._timestamps, self._last)
        return self._last


class _JoinRecorder:
    """Wrapper recording explicit join timeouts passed to ``WorkerThread``."""

    def __init__(self, original_join) -> None:
        """Store the unbound original ``join`` method.

        :param original_join: Unbound ``WorkerThread.join`` method.
        """
        self._original_join = original_join
        self.timeouts: list[float] = []

    def __get__(self, instance, owner=None):
        """Bind the worker thread instance like a standard method descriptor.

        :param instance: Bound ``WorkerThread`` instance or ``None``.
        :param owner: Owner class.
        :returns: Bound callable or descriptor itself.
        """
        if instance is None:
            return self
        return functools.partial(self.record, instance)

    def record(
        self,
        worker: WorkerThread,
        timeout: float | None = None,
    ) -> None:
        """Record non-None timeouts before calling the original join method.

        :param worker: Worker thread instance being joined.
        :param timeout: Timeout argument passed to ``worker.join()``.
        """
        if timeout is not None:
            self.timeouts.append(timeout)
        self._original_join(worker, timeout)


def _make_pool() -> ThreadPool:
    """Create a thread pool attached to an unbound HTTPServer.

    :returns: Configured worker thread pool.
    """
    server = HTTPServer(
        bind_addr=(ANY_INTERFACE_IPV4, EPHEMERAL_PORT),
        gateway=Gateway,
        minthreads=_EXPECTED_WORKERS,
        maxthreads=_EXPECTED_WORKERS,
    )
    return server.requests


def test_stop_clamps_join_timeout_to_zero(monkeypatch) -> None:
    """Stop should never pass a negative remaining timeout to worker.join.

    :param monkeypatch: Pytest fixture for patching attributes.
    """
    pool = _make_pool()
    recorder = _JoinRecorder(WorkerThread.join)
    fake_clock = _FakeClock(_CLOCK_TICKS)
    monkeypatch.setattr(threadpool_mod.time, 'time', fake_clock)
    monkeypatch.setattr(WorkerThread, 'join', recorder)

    with contextlib.ExitStack() as stack:
        stack.callback(pool.stop, _WAIT_TIMEOUT)
        pool.start()
        pool.stop(timeout=_STOP_TIMEOUT)

    assert len(recorder.timeouts) == _EXPECTED_WORKERS
    assert min(recorder.timeouts) == 0
    assert pool.server.stats['Threads'](pool.server.stats) == 0

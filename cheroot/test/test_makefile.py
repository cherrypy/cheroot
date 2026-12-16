"""Tests for :py:mod:`cheroot.makefile`."""

import socket

from cheroot import makefile


class MockSocket:
    """A mock socket."""

    def __init__(self):
        """Initialize :py:class:`MockSocket`."""
        self.messages = []

    def recv_into(self, buf):
        """Simulate ``recv_into`` for Python 3."""
        if not self.messages:
            return 0
        msg = self.messages.pop(0)
        for index, byte in enumerate(msg):
            buf[index] = byte
        return len(msg)

    def recv(self, size):
        """Simulate ``recv`` for Python 2."""
        try:
            return self.messages.pop(0)
        except IndexError:
            return ''

    def send(self, val):
        """Simulate a send."""
        return len(val)

    def _decref_socketios(self):
        """Emulate socket I/O reference decrement."""
        # Ref: https://github.com/cherrypy/cheroot/issues/734


def test_bytes_read():
    """Reader should capture bytes read."""
    sock = MockSocket()
    sock.messages.append(b'foo')
    rfile = makefile.MakeFile(sock, 'r')
    rfile.read()
    assert rfile.bytes_read == 3


def test_bytes_written():
    """Writer should capture bytes written."""
    sock = MockSocket()
    sock.messages.append(b'foo')
    wfile = makefile.MakeFile(sock, 'w')
    wfile.write(b'bar')
    assert wfile.bytes_written == 3


def test_nonblocking_read_returns_none() -> None:
    """Reader should handle non-blocking reads returning None."""
    payload = b'foo'
    sock_read, sock_write = socket.socketpair()
    with sock_read:
        with sock_write:
            sock_read.settimeout(0)
            with makefile.MakeFile(sock_read, 'r') as rfile:
                assert rfile.read(1) is None
                assert rfile.readline() == b''
                assert rfile.bytes_read == 0

                sock_write.sendall(payload)
                assert rfile.read(len(payload)) == payload
                assert rfile.bytes_read == len(payload)

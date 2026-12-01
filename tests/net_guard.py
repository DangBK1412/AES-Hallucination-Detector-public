# -*- coding: utf-8 -*-
"""2F-1 task 3: BLOCK all network connections leaving the machine (only loopback is allowed: local Ollama/MongoDB) and
RECORD every attempt - used in tests and in eval/check_offline_network.py to confirm "lookup disabled = 0 network requests".
    with block_external() as attempts:
        ...
    assert attempts == []
"""
import contextlib
import ipaddress
import socket

_LOCAL_NAMES = {"localhost", "127.0.0.1", "::1", "0.0.0.0", ""}


def _is_local(host):
    if host is None:
        return True
    h = str(host).strip("[]").lower()
    if h in _LOCAL_NAMES:
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


@contextlib.contextmanager
def block_external():
    """Inside the `with` block: connecting/resolving a name to a non-loopback address -> recorded in the list and raises OSError."""
    attempts = []
    orig_connect, orig_connect_ex = socket.socket.connect, socket.socket.connect_ex
    orig_create, orig_gai = socket.create_connection, socket.getaddrinfo

    def _check(kind, host, port=None):
        if not _is_local(host):
            attempts.append((kind, str(host), port))
            raise OSError(f"net_guard: blocked outbound connection to {host}:{port}")

    def connect(self, address):
        if isinstance(address, tuple):
            _check("connect", address[0], address[1] if len(address) > 1 else None)
        return orig_connect(self, address)

    def connect_ex(self, address):
        if isinstance(address, tuple):
            _check("connect_ex", address[0], address[1] if len(address) > 1 else None)
        return orig_connect_ex(self, address)

    def create_connection(address, *a, **k):
        _check("create_connection", address[0], address[1])
        return orig_create(address, *a, **k)

    def getaddrinfo(host, port, *a, **k):
        _check("getaddrinfo", host, port)
        return orig_gai(host, port, *a, **k)

    socket.socket.connect, socket.socket.connect_ex = connect, connect_ex
    socket.create_connection, socket.getaddrinfo = create_connection, getaddrinfo
    try:
        yield attempts
    finally:
        socket.socket.connect, socket.socket.connect_ex = orig_connect, orig_connect_ex
        socket.create_connection, socket.getaddrinfo = orig_create, orig_gai

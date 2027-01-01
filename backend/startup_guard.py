"""Startup port guard: bind the configured endpoint first, refuse if it is taken, stop nothing.

backend/main.py used to "free" port 8000 at startup by taskkill-ing whatever netstat showed LISTENING on a
line containing ":8000" (hard-coded, regardless of config.PORT), so a second backend from another checkout
or a dev instance on another port could kill the live backend.

Installed uvicorn (0.30) runs the application lifespan (DB init, agents, trading/scan/sentinel tasks) BEFORE
binding its host/port, and only then reports a bind error. A reachability probe that misses a conflict would
therefore still run app startup. Instead, serve() binds the configured endpoint itself, in the configured
address family, before any server or lifespan exists, and hands the already-bound socket to uvicorn
(uvicorn.Server.run(sockets=[...]), the same path uvicorn.run uses for reload). A bind failure exits
non-zero with a message; no process is stopped, and no check-then-bind race remains.

Host contract: a host containing ':' is IPv6 (IPV6_V6ONLY, matching asyncio's own IPv6 binds); anything else
is IPv4. "" or "0.0.0.0" means all IPv4 interfaces.

Tested by backend/tests/test_startup_guard.py.
"""
import socket
import sys
from typing import Any, Callable

STARTUP_FAILURE = 3  # same code uvicorn.run uses when the server never started


def listen_family(host: str) -> socket.AddressFamily:
    """Address family for the configured bind host."""
    return socket.AF_INET6 if ":" in host else socket.AF_INET


def _wildcard(family: socket.AddressFamily) -> str:
    return "::" if family == socket.AF_INET6 else "0.0.0.0"  # nosec B104 - probe/bind target chosen from the configured family


def _exclusive_socket(family: socket.AddressFamily, host: str, port: int) -> socket.socket:
    """Bind (host, port) with exclusive-use semantics; raises OSError if the address is taken."""
    sock = socket.socket(family, socket.SOCK_STREAM)
    try:
        if sys.platform == "win32":
            # Without this, Windows may let a second socket share an address that is already bound.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            # POSIX: allows rebinding over TIME_WAIT only; an active listener still makes bind() fail.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if family == socket.AF_INET6:
            sock.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
        sock.bind((host, port))
    except OSError:
        sock.close()
        raise
    return sock


def bind_listen_socket(host: str, port: int) -> socket.socket:
    """Bind host:port exclusively and return the socket; exit with a message if the port is taken.

    For a specific host, first check that the same family's wildcard address is bindable on that port:
    Windows otherwise lets a specific bind sit on top of another process's wildcard listener (the live
    backend holds 0.0.0.0 while config.HOST defaults to 127.0.0.1). Any OSError refuses (fail closed).
    """
    family = listen_family(host)
    bind_host = host or "0.0.0.0"  # nosec B104 - "" already means all IPv4 interfaces; made explicit
    try:
        if port and bind_host != _wildcard(family):
            _exclusive_socket(family, _wildcard(family), port).close()
        return _exclusive_socket(family, bind_host, port)
    except OSError as exc:
        raise SystemExit(
            f"[startup_guard] Cannot bind {bind_host}:{port} ({exc}); refusing to start. Nothing was "
            f"stopped and no application startup ran. If a previous instance of this backend holds the port, "
            f"stop it first (start_backend.ps1 stops this checkout's own backend), or set PORT to a free port."
        ) from None


def _make_uvicorn_server(**config_kwargs: Any) -> Any:
    import uvicorn  # imported here so the guard stays importable and testable without a server

    return uvicorn.Server(uvicorn.Config(**config_kwargs))


def serve(app: str, host: str, port: int, *,
          bind: Callable[[str, int], Any] = bind_listen_socket,
          make_server: Callable[..., Any] = _make_uvicorn_server,
          **uvicorn_kwargs: Any) -> None:
    """Bind first (refusing on failure), then run uvicorn on the already-bound socket."""
    sock = bind(host, port)
    server = make_server(app=app, host=host, port=port, **uvicorn_kwargs)
    server.run(sockets=[sock])
    if not server.started:
        raise SystemExit(STARTUP_FAILURE)

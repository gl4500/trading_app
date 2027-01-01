"""Startup port guard: refuse to start when the configured port already has a listener.

backend/main.py used to "free" port 8000 at startup by taskkill-ing whatever netstat showed LISTENING on a
line containing ":8000" (hard-coded, regardless of config.PORT). A second backend, from another checkout or
a dev instance on another port, could therefore kill the live backend. This module replaces that with a
read-only check: if something already accepts connections on our port, exit with a clear message and stop
nothing. Stopping a previous instance, if wanted, is the launcher's job (start_backend.ps1 stops only this
checkout's own backend).

Stdlib only; tested by backend/tests/test_startup_guard.py.
"""
import socket

_WILDCARD_HOSTS = {"", "0.0.0.0", "::"}  # nosec B104 - compared against config.HOST to pick a probe address; nothing binds here


def probe_host(bind_host: str) -> str:
    """Host to probe for a listener: a wildcard bind is reachable on loopback."""
    return "127.0.0.1" if bind_host in _WILDCARD_HOSTS else bind_host


def port_is_listening(port: int, host: str = "127.0.0.1", timeout: float = 1.0) -> bool:
    """True when a TCP connection to host:port succeeds (some process is listening there)."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def ensure_port_free(port: int, bind_host: str) -> None:
    """Exit (non-zero, with a message) if port already has a listener; otherwise return None."""
    host = probe_host(bind_host)
    if port_is_listening(port, host):
        raise SystemExit(
            f"[startup_guard] Port {port} on {host} is already in use; refusing to start. "
            f"Nothing was stopped. If that is a previous instance of this backend, stop it first "
            f"(start_backend.ps1 stops this checkout's own backend), or set PORT to a free port."
        )

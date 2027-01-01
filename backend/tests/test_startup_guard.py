"""backend/main.py used to free port 8000 at startup by taskkill-ing whatever netstat showed LISTENING on a
line containing ":8000" (hard-coded, regardless of config.PORT), so a second backend could kill the live one.

Startup must instead (1) bind its configured endpoint itself, in the configured address family, BEFORE the
app lifespan runs (installed uvicorn 0.30 runs lifespan startup - DB, agents, trading tasks - before its own
bind), (2) refuse with a non-zero exit and stop nothing when that bind fails, and (3) hand the already-bound
socket to uvicorn so no check-then-bind race remains (review X-46)."""
import tests._isolation  # noqa: F401  (must be first, see test_db_isolation)
import ast
import socket
import unittest
from pathlib import Path

import startup_guard
from startup_guard import STARTUP_FAILURE, bind_listen_socket, listen_family, serve

MAIN = Path(__file__).resolve().parents[1] / "main.py"


def _listener(host: str = "127.0.0.1", family: int = socket.AF_INET) -> socket.socket:
    s = socket.socket(family, socket.SOCK_STREAM)
    if family == socket.AF_INET6:
        s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
    s.bind((host, 0))
    s.listen(16)
    return s


def _ipv6_loopback_available() -> bool:
    if not socket.has_ipv6:
        return False
    try:
        _listener("::1", socket.AF_INET6).close()
        return True
    except OSError:
        return False


class ListenFamily(unittest.TestCase):
    # Deterministic case table (Hypothesis is not installed in the runtime; installs need the operator).
    CASES = [("127.0.0.1", socket.AF_INET), ("0.0.0.0", socket.AF_INET), ("", socket.AF_INET),
             ("192.168.1.5", socket.AF_INET), ("localhost", socket.AF_INET),
             ("::", socket.AF_INET6), ("::1", socket.AF_INET6), ("fe80::1", socket.AF_INET6)]

    def test_family_follows_configured_host(self):
        for host, family in self.CASES:
            with self.subTest(host=host):
                self.assertEqual(listen_family(host), family)


class BindListenSocket(unittest.TestCase):
    def test_binds_free_ipv4_port_and_returns_the_socket(self):
        s = bind_listen_socket("127.0.0.1", 0)
        try:
            self.assertEqual(s.family, socket.AF_INET)
            self.assertNotEqual(s.getsockname()[1], 0)
        finally:
            s.close()

    def test_refuses_occupied_ipv4_port_and_leaves_holder_listening(self):
        holder = _listener()
        port = holder.getsockname()[1]
        try:
            with self.assertRaises(SystemExit) as cm:
                bind_listen_socket("127.0.0.1", port)
            self.assertIsInstance(cm.exception.code, str)  # message => exit status 1
            self.assertIn(str(port), cm.exception.code)
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                pass  # holder still accepts connections: nothing was stopped
        finally:
            holder.close()

    def test_refuses_ipv4_wildcard_when_loopback_is_held(self):
        holder = _listener("127.0.0.1")
        try:
            with self.assertRaises(SystemExit):
                bind_listen_socket("0.0.0.0", holder.getsockname()[1])
        finally:
            holder.close()

    def test_refuses_loopback_when_ipv4_wildcard_is_held(self):
        # Windows lets a specific-address bind sit on top of another socket's wildcard bind; the live
        # backend holds 0.0.0.0 while config.HOST defaults to 127.0.0.1, so this must still refuse.
        holder = _listener("0.0.0.0")
        try:
            with self.assertRaises(SystemExit):
                bind_listen_socket("127.0.0.1", holder.getsockname()[1])
        finally:
            holder.close()

    @unittest.skipUnless(_ipv6_loopback_available(), "IPv6 loopback not available on this host")
    def test_refuses_ipv6_loopback_when_ipv6_wildcard_is_held(self):
        holder = _listener("::", socket.AF_INET6)
        try:
            with self.assertRaises(SystemExit):
                bind_listen_socket("::1", holder.getsockname()[1])
        finally:
            holder.close()

    @unittest.skipUnless(_ipv6_loopback_available(), "IPv6 loopback not available on this host")
    def test_refuses_occupied_ipv6_only_port(self):
        holder = _listener("::1", socket.AF_INET6)
        try:
            with self.assertRaises(SystemExit):
                bind_listen_socket("::1", holder.getsockname()[1])
        finally:
            holder.close()

    @unittest.skipUnless(_ipv6_loopback_available(), "IPv6 loopback not available on this host")
    def test_refuses_ipv6_wildcard_when_ipv6_port_is_held(self):
        holder = _listener("::", socket.AF_INET6)
        try:
            with self.assertRaises(SystemExit):
                bind_listen_socket("::", holder.getsockname()[1])
        finally:
            holder.close()

    def test_guard_module_has_no_process_control(self):
        tree = ast.parse(Path(startup_guard.__file__).read_text(encoding="utf-8"))
        imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        imported |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        self.assertFalse(imported & {"subprocess", "signal", "psutil", "os", "ctypes"}, imported)


class FakeServer:
    def __init__(self, started: bool = True):
        self.started = started
        self.run_calls = []

    def run(self, sockets=None):
        self.run_calls.append(sockets)


class ServeWorkflow(unittest.TestCase):
    """Connected entry-point workflow with controlled bind/server boundaries: no app import, no real server."""

    def setUp(self):
        self.binds, self.servers, self.sock = [], [], object()

    def _bind_ok(self, host, port):
        self.binds.append((host, port))
        return self.sock

    def _bind_refuses(self, host, port):
        self.binds.append((host, port))
        raise SystemExit(f"port {port} busy")

    def _make_server(self, **kwargs):
        server = FakeServer()
        self.servers.append((kwargs, server))
        return server

    def test_occupied_port_refuses_before_any_server_or_lifespan(self):
        with self.assertRaises(SystemExit) as cm:
            serve("main:app", "127.0.0.1", 8123, bind=self._bind_refuses, make_server=self._make_server)
        self.assertNotIn(cm.exception.code, (0, None))
        self.assertEqual(self.binds, [("127.0.0.1", 8123)])
        self.assertEqual(self.servers, [])  # no server built => uvicorn lifespan never runs

    def test_free_port_launches_once_on_the_prebound_socket(self):
        serve("main:app", "0.0.0.0", 8124, bind=self._bind_ok, make_server=self._make_server,
              log_level="info", ws_ping_interval=20)
        self.assertEqual(self.binds, [("0.0.0.0", 8124)])
        self.assertEqual(len(self.servers), 1)
        kwargs, server = self.servers[0]
        self.assertEqual((kwargs["app"], kwargs["host"], kwargs["port"]), ("main:app", "0.0.0.0", 8124))
        self.assertEqual((kwargs["log_level"], kwargs["ws_ping_interval"]), ("info", 20))
        self.assertEqual(server.run_calls, [[self.sock]])

    def test_server_that_never_started_exits_with_startup_failure(self):
        def make_unstarted(**kwargs):
            return FakeServer(started=False)
        with self.assertRaises(SystemExit) as cm:
            serve("main:app", "127.0.0.1", 8125, bind=self._bind_ok, make_server=make_unstarted)
        self.assertEqual(cm.exception.code, STARTUP_FAILURE)


class MainEntryPoint(unittest.TestCase):
    """Static checks on main.py's `if __name__ == "__main__":` block (it cannot be run under test)."""

    @classmethod
    def setUpClass(cls):
        text = MAIN.read_text(encoding="utf-8")
        blocks = [n for n in ast.parse(text).body if isinstance(n, ast.If)
                  and isinstance(n.test, ast.Compare) and getattr(n.test.left, "id", "") == "__name__"]
        assert len(blocks) == 1, "expected exactly one __main__ block"
        cls.block = blocks[0]
        cls.src = ast.get_source_segment(text, blocks[0])

    def test_main_block_no_longer_kills_port_holders(self):
        for forbidden in ("taskkill", "netstat", ":8000", "subprocess"):
            self.assertNotIn(forbidden, self.src)

    def test_main_block_launches_only_through_serve_with_configured_endpoint(self):
        calls = [n for n in ast.walk(self.block) if isinstance(n, ast.Call)]
        names = [ast.unparse(c.func) for c in calls]
        self.assertNotIn("uvicorn.run", names)
        serve_calls = [c for c in calls if ast.unparse(c.func) == "serve"]
        self.assertEqual(len(serve_calls), 1)
        args = [ast.unparse(a) for a in serve_calls[0].args]
        self.assertEqual(args[:3], ["'main:app'", "config.HOST", "config.PORT"])


if __name__ == "__main__":
    unittest.main()

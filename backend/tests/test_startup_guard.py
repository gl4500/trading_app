"""backend/main.py used to free port 8000 at startup by taskkill-ing whatever netstat showed LISTENING on a
line containing ":8000", hard-coded regardless of config.PORT. A second backend (another checkout, or a dev
instance on PORT=8002) would therefore kill the live backend. Startup must instead REFUSE to start when its
own configured port already has a listener, and must never stop another process."""
import tests._isolation  # noqa: F401  (must be first, see test_db_isolation)
import ast
import socket
import unittest
from pathlib import Path

import startup_guard
from startup_guard import ensure_port_free, port_is_listening, probe_host

MAIN = Path(__file__).resolve().parents[1] / "main.py"


def _listener() -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    s.listen(16)  # never accept()s: room for several probe connections
    return s


def _free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class PortIsListening(unittest.TestCase):
    def test_true_when_a_listener_holds_the_port(self):
        s = _listener()
        try:
            self.assertTrue(port_is_listening(s.getsockname()[1]))
        finally:
            s.close()

    def test_false_when_nothing_listens(self):
        self.assertFalse(port_is_listening(_free_port()))


class ProbeHost(unittest.TestCase):
    def test_wildcard_binds_are_probed_on_loopback(self):
        for host in ("0.0.0.0", "", "::"):
            self.assertEqual(probe_host(host), "127.0.0.1")

    def test_specific_host_is_probed_as_is(self):
        self.assertEqual(probe_host("127.0.0.1"), "127.0.0.1")
        self.assertEqual(probe_host("192.168.1.5"), "192.168.1.5")


class EnsurePortFree(unittest.TestCase):
    def test_refuses_to_start_when_port_is_taken(self):
        s = _listener()
        port = s.getsockname()[1]
        try:
            with self.assertRaises(SystemExit) as cm:
                ensure_port_free(port, "127.0.0.1")
            self.assertNotEqual(cm.exception.code, 0)
            self.assertIn(str(port), str(cm.exception.code) if isinstance(cm.exception.code, str) else "")
            # The holder is untouched: it still accepts connections.
            self.assertTrue(port_is_listening(port))
        finally:
            s.close()

    def test_returns_quietly_when_port_is_free(self):
        self.assertIsNone(ensure_port_free(_free_port(), "127.0.0.1"))

    def test_guard_module_imports_only_socket(self):
        # No subprocess/os/signal/psutil import means no way to stop another process.
        tree = ast.parse(Path(startup_guard.__file__).read_text(encoding="utf-8"))
        imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        imported |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
        self.assertEqual(imported, {"socket"})


class MainEntryPoint(unittest.TestCase):
    """Static checks on main.py's `if __name__ == "__main__":` block (it cannot be run under test)."""

    @classmethod
    def setUpClass(cls):
        tree = ast.parse(MAIN.read_text(encoding="utf-8"))
        blocks = [n for n in tree.body if isinstance(n, ast.If)
                  and isinstance(n.test, ast.Compare) and getattr(n.test.left, "id", "") == "__name__"]
        assert len(blocks) == 1, "expected exactly one __main__ block"
        cls.src = ast.get_source_segment(MAIN.read_text(encoding="utf-8"), blocks[0])

    def test_main_block_no_longer_kills_port_holders(self):
        for forbidden in ("taskkill", "netstat", ":8000"):
            self.assertNotIn(forbidden, self.src)

    def test_main_block_guards_its_configured_port_before_uvicorn(self):
        self.assertIn("ensure_port_free(config.PORT, config.HOST)", self.src)
        self.assertLess(self.src.index("ensure_port_free("), self.src.index("uvicorn.run("))


if __name__ == "__main__":
    unittest.main()

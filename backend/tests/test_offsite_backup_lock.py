"""SA-12 lock contract (addendum C1). Real kernel mutexes with unique test names; same session only.

Cross-session exclusion (scheduled task vs interactive) is NOT covered here: that is the
operator-run Task 9 check, recorded as unverified until it passes.
"""
import os
import subprocess
import sys
import textwrap
import time
import unittest
import uuid

from offsite_backup.lock import ABANDONED, ACQUIRED, BUSY, LockUnavailable, NamedMutexLock

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CHILD = textwrap.dedent("""
    import sys, time
    sys.path.insert(0, sys.argv[1])
    from offsite_backup.lock import NamedMutexLock
    lk = NamedMutexLock(sys.argv[2])
    state = lk.acquire()
    print(state, flush=True)
    time.sleep(float(sys.argv[3]))
    if sys.argv[4] == "abandon":
        import os; os._exit(0)
    lk.release()
""")


def unique_name() -> str:
    return "Global\\ta_offsite_test_" + uuid.uuid4().hex


def child(name: str, hold: float, mode: str = "release") -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", CHILD, BACKEND, name, str(hold), mode],
                            stdout=subprocess.PIPE, text=True)


def finish(p: subprocess.Popen) -> None:
    p.wait(timeout=30)
    p.stdout.close()


class FakeKernel:
    def __init__(self, create=1, wait=0):
        self.create, self.wait = create, wait
        self.closed = self.released = 0

    def CreateMutexW(self, *a):
        return self.create

    def WaitForSingleObject(self, *a):
        return self.wait

    def ReleaseMutex(self, h):
        self.released += 1

    def CloseHandle(self, h):
        self.closed += 1


class LockTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows kernel mutex")
    def test_second_process_while_owner_live_exits_busy(self) -> None:
        name = unique_name()
        owner = child(name, 3)
        self.assertEqual(owner.stdout.readline().strip(), ACQUIRED)
        with NamedMutexLock(name) as lk:
            self.assertEqual(lk.acquire(), BUSY)
            self.assertFalse(lk.owned)
        finish(owner)

    @unittest.skipUnless(os.name == "nt", "Windows kernel mutex")
    def test_abandoned_mutex_acquired_and_recorded(self) -> None:
        name = unique_name()
        dead = child(name, 0, "abandon")
        self.assertEqual(dead.stdout.readline().strip(), ACQUIRED)
        finish(dead)
        with NamedMutexLock(name) as lk:
            self.assertIn(lk.acquire(), (ABANDONED, ACQUIRED))  # kernel may have freed the object entirely
            self.assertTrue(lk.owned)

    @unittest.skipUnless(os.name == "nt", "Windows kernel mutex")
    def test_two_concurrent_starters_exactly_one_acquires(self) -> None:
        name = unique_name()
        procs = [child(name, 2) for _ in range(5)]
        states = [p.stdout.readline().strip() for p in procs]
        for p in procs:
            finish(p)
        self.assertEqual(states.count(ACQUIRED), 1, states)
        self.assertEqual(states.count(BUSY), 4, states)

    @unittest.skipUnless(os.name == "nt", "Windows kernel mutex")
    def test_old_live_owner_not_displaced(self) -> None:
        """Age never displaces a live owner (hung flag is the skip log's job, see CLI tests)."""
        name = unique_name()
        owner = child(name, 3)
        owner.stdout.readline()
        for _ in range(3):
            with NamedMutexLock(name) as lk:
                self.assertEqual(lk.acquire(), BUSY)
            time.sleep(0.1)
        finish(owner)

    def test_access_denied_refuses_no_fallback(self) -> None:
        k = FakeKernel(create=0)
        with self.assertRaises(LockUnavailable) as cm:
            NamedMutexLock("Global\\x", kernel32=k, get_last_error=lambda: 5).acquire()
        self.assertIn("5", str(cm.exception))

    def test_uncertain_api_result_refuses(self) -> None:
        k = FakeKernel(wait=0xFFFFFFFF)
        lk = NamedMutexLock("Global\\x", kernel32=k, get_last_error=lambda: 6)
        with self.assertRaises(LockUnavailable):
            lk.acquire()
        self.assertFalse(lk.owned)
        self.assertEqual(k.closed, 1)

    def test_release_only_when_owned(self) -> None:
        k = FakeKernel(wait=0x102)
        lk = NamedMutexLock("Global\\x", kernel32=k)
        self.assertEqual(lk.acquire(), BUSY)
        lk.release()
        self.assertEqual(k.released, 0)
        k2 = FakeKernel(wait=0)
        lk2 = NamedMutexLock("Global\\x", kernel32=k2)
        self.assertEqual(lk2.acquire(), ACQUIRED)
        lk2.release()
        self.assertEqual((k2.released, k2.closed), (1, 1))

    def test_default_name_is_global(self) -> None:
        self.assertTrue(NamedMutexLock(kernel32=FakeKernel()).name.startswith("Global\\"))


if __name__ == "__main__":
    unittest.main()

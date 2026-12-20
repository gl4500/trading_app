"""SA-1: the DB snapshot is consistent and its facts describe the snapshot file.

Uses temp databases only; never the live trading.db.
"""
import os
import sqlite3
import tempfile
import threading
import time
import unittest

from offsite_backup.db_snapshot import (
    DbFacts,
    db_facts,
    facts_from_dict,
    facts_to_dict,
    snapshot_db,
)


def _make_db(path: str, n_trades: int = 5) -> None:
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE agents (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL);
        CREATE TABLE trades (id INTEGER PRIMARY KEY AUTOINCREMENT, agent_id INTEGER NOT NULL,
            symbol TEXT NOT NULL, action TEXT NOT NULL, shares REAL NOT NULL, price REAL NOT NULL,
            timestamp TEXT NOT NULL, FOREIGN KEY (agent_id) REFERENCES agents(id));
        CREATE INDEX idx_trades_agent ON trades(agent_id);
        CREATE TABLE schema_version (version INTEGER PRIMARY KEY, applied_at TEXT);
        INSERT INTO schema_version VALUES (1, 'x'), (5, 'y');
        INSERT INTO agents (name) VALUES ('MR');
        """
    )
    for i in range(n_trades):
        con.execute(
            "INSERT INTO trades (agent_id, symbol, action, shares, price, timestamp) VALUES (1,?,?,?,?,?)",
            ("AAA", "BUY", 1.0 + i, 10.0 + i, f"2026-01-0{i + 1}"),
        )
    con.commit()
    con.close()


class DbSnapshotTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.src = os.path.join(self.tmp.name, "src.db")
        self.dst = os.path.join(self.tmp.name, "dst.db")
        _make_db(self.src)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_snapshot_facts_match_snapshot_file(self) -> None:
        """SA-1: returned facts equal facts recomputed from the destination file."""
        facts = snapshot_db(self.src, self.dst)
        self.assertIsInstance(facts, DbFacts)
        self.assertEqual(facts, db_facts(self.dst))
        self.assertEqual(facts.schema_version, 5)
        self.assertEqual(facts.tables["trades"].rows, 5)
        self.assertEqual((facts.tables["trades"].min_rowid, facts.tables["trades"].max_rowid), (1, 5))
        self.assertIn("idx_trades_agent", facts.schema_sql)

    def test_content_hash_changes_on_one_cell_edit(self) -> None:
        """SA-1: one changed cell changes only that table's content hash."""
        before = db_facts(self.src)
        con = sqlite3.connect(self.src)
        con.execute("UPDATE trades SET price = price + 0.01 WHERE id = 3")
        con.commit()
        con.close()
        after = db_facts(self.src)
        self.assertNotEqual(before.tables["trades"].content_sha256, after.tables["trades"].content_sha256)
        self.assertEqual(before.tables["agents"].content_sha256, after.tables["agents"].content_sha256)

    def test_source_unchanged_after_snapshot(self) -> None:
        """SA-1: the source is opened read-only; bytes and mtime are unchanged."""
        with open(self.src, "rb") as f:
            before = f.read()
        mtime = os.stat(self.src).st_mtime_ns
        snapshot_db(self.src, self.dst)
        with open(self.src, "rb") as f:
            self.assertEqual(before, f.read())
        self.assertEqual(mtime, os.stat(self.src).st_mtime_ns)

    def test_snapshot_consistent_under_concurrent_insert(self) -> None:
        """SA-1: facts describe the snapshot even while a writer inserts into the source."""
        stop = threading.Event()

        def writer() -> None:
            con = sqlite3.connect(self.src, timeout=5)
            i = 0
            while not stop.is_set():
                con.execute(
                    "INSERT INTO trades (agent_id, symbol, action, shares, price, timestamp) "
                    "VALUES (1,'BBB','BUY',1,1,?)",
                    (f"w{i}",),
                )
                con.commit()
                i += 1
                time.sleep(0.001)
            con.close()

        t = threading.Thread(target=writer)
        t.start()
        try:
            time.sleep(0.05)
            facts = snapshot_db(self.src, self.dst)
        finally:
            stop.set()
            t.join()
        self.assertEqual(facts, db_facts(self.dst))

    def test_facts_dict_roundtrip(self) -> None:
        """SA-1: canonical dict serialization round-trips exactly."""
        facts = db_facts(self.src)
        d = facts_to_dict(facts)
        self.assertEqual(facts_from_dict(d), facts)
        self.assertEqual(sorted(d), ["schema_sql", "schema_version", "tables"])


if __name__ == "__main__":
    unittest.main()

"""Shared fixtures for offsite_backup tests (not a test module). Temp files only."""
import os
import sqlite3

from tests.test_offsite_backup_capture import build_backend

SCHEMA = """
CREATE TABLE agents (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE NOT NULL);
CREATE TABLE trades (id INTEGER PRIMARY KEY AUTOINCREMENT, agent_id INTEGER NOT NULL, symbol TEXT NOT NULL,
  action TEXT NOT NULL, shares REAL NOT NULL, price REAL NOT NULL, timestamp TEXT NOT NULL,
  FOREIGN KEY (agent_id) REFERENCES agents(id));
CREATE TABLE performance (id INTEGER PRIMARY KEY AUTOINCREMENT, agent_id INTEGER NOT NULL, timestamp TEXT NOT NULL,
  total_value REAL NOT NULL, cash REAL NOT NULL, FOREIGN KEY (agent_id) REFERENCES agents(id));
CREATE TABLE portfolios (id INTEGER PRIMARY KEY AUTOINCREMENT, agent_id INTEGER NOT NULL, symbol TEXT NOT NULL,
  shares REAL NOT NULL DEFAULT 0, FOREIGN KEY (agent_id) REFERENCES agents(id), UNIQUE(agent_id, symbol));
CREATE TABLE schema_version (version INTEGER PRIMARY KEY, applied_at TEXT);
INSERT INTO schema_version VALUES (5, 'x');
"""


def make_ledger_db(path: str, *, consistent: bool = True) -> None:
    """Agent 1 consistent (BUY 10 @ 10, SELL 4 @ 12); agent 2 has no trades."""
    if os.path.exists(path):
        os.remove(path)
    con = sqlite3.connect(path)
    con.executescript(SCHEMA)
    con.execute("INSERT INTO agents (name) VALUES ('MR'), ('Idle')")
    con.execute("INSERT INTO trades (agent_id, symbol, action, shares, price, timestamp) VALUES "
                "(1,'AAA','BUY',10,10,'2026-12-01T10:00:00'), (1,'AAA','SELL',4,12,'2026-12-02T10:00:00')")
    cash = 100000 - 100 + 48
    con.execute("INSERT INTO performance (agent_id, timestamp, total_value, cash) VALUES "
                "(1,'2026-12-02T10:01:00',?,?)", (cash + 72, cash if consistent else cash + 5))
    con.execute("INSERT INTO portfolios (agent_id, symbol, shares) VALUES (1,'AAA',6)")
    con.commit()
    con.close()


def build_backend_with_ledger(root: str) -> str:
    backend = build_backend(root)
    make_ledger_db(os.path.join(backend, "trading.db"))
    return backend


def add_trade(db: str, agent: int, symbol: str, action: str, shares: float, price: float, ts: str) -> None:
    con = sqlite3.connect(db)
    con.execute("INSERT INTO trades (agent_id, symbol, action, shares, price, timestamp) VALUES (?,?,?,?,?,?)",
                (agent, symbol, action, shares, price, ts))
    con.commit()
    con.close()

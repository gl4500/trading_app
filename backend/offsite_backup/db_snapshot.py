"""Consistent SQLite snapshot with facts computed from the snapshot itself (SA-1).

The live database is opened read-only (``mode=ro``) and copied with the SQLite
online backup API, which yields a transaction-consistent copy. Every fact is
computed from the destination file, never from the moving source.
"""
from __future__ import annotations

import hashlib
import sqlite3
from dataclasses import asdict, dataclass
from typing import Callable, Dict, Optional


@dataclass(frozen=True)
class TableFacts:
    rows: int
    min_rowid: Optional[int]
    max_rowid: Optional[int]
    content_sha256: str


@dataclass(frozen=True)
class DbFacts:
    schema_sql: Dict[str, str]
    schema_version: int
    tables: Dict[str, TableFacts]


def _ro_uri(path: str) -> str:
    return "file:" + path.replace("\\", "/") + "?mode=ro"


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _table_facts(con: sqlite3.Connection, table: str) -> TableFacts:
    q = _quote(table)
    rows, lo, hi = con.execute(f"SELECT COUNT(*), MIN(rowid), MAX(rowid) FROM {q}").fetchone()  # nosec B608 - identifier quoted, read-only
    digest = hashlib.sha256()
    for row in con.execute(f"SELECT * FROM {q} ORDER BY rowid"):  # nosec B608 - identifier quoted, read-only
        digest.update(repr(tuple(row)).encode("utf-8"))
        digest.update(b"\n")
    return TableFacts(rows=rows, min_rowid=lo, max_rowid=hi, content_sha256=digest.hexdigest())


def _facts_from_connection(con: sqlite3.Connection) -> DbFacts:
    schema_rows = con.execute(
        "SELECT type, name, sql FROM sqlite_master "
        "WHERE type IN ('table','index') AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    schema_sql = {name: (sql or "") for _type, name, sql in schema_rows}
    tables = {name: _table_facts(con, name) for typ, name, _sql in schema_rows if typ == "table"}
    version = 0
    if "schema_version" in tables:
        version = con.execute("SELECT COALESCE(MAX(version), 0) FROM schema_version").fetchone()[0]
    return DbFacts(schema_sql=schema_sql, schema_version=int(version), tables=tables)


def db_facts(path: str) -> DbFacts:
    """Compute facts for the database file at ``path`` (opened read-only)."""
    con = sqlite3.connect(_ro_uri(path), uri=True)
    try:
        return _facts_from_connection(con)
    finally:
        con.close()


BACKUP_PAGES_PER_STEP = 256


def snapshot_db(src_path: str, dest_path: str, check: Optional[Callable[[], None]] = None) -> DbFacts:
    """Copy ``src_path`` to ``dest_path`` with the online backup API; return the copy's facts.

    With ``check``, the copy runs in steps and ``check`` is called after each step; an exception
    from it aborts the copy (X-33 deadline)."""
    src = sqlite3.connect(_ro_uri(src_path), uri=True)
    try:
        dst = sqlite3.connect(dest_path)
        try:
            if check is None:
                src.backup(dst)
            else:
                src.backup(dst, pages=BACKUP_PAGES_PER_STEP, progress=lambda *_: check())
        finally:
            dst.close()
    finally:
        src.close()
    return db_facts(dest_path)


def facts_to_dict(f: DbFacts) -> dict:
    return {
        "schema_sql": dict(sorted(f.schema_sql.items())),
        "schema_version": f.schema_version,
        "tables": {name: asdict(t) for name, t in sorted(f.tables.items())},
    }


def facts_from_dict(d: dict) -> DbFacts:
    return DbFacts(
        schema_sql=dict(d["schema_sql"]),
        schema_version=int(d["schema_version"]),
        tables={name: TableFacts(**t) for name, t in d["tables"].items()},
    )

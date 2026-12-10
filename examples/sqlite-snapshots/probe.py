"""Compare three SQLite snapshot paths with reader and WAL state controlled."""

from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory


SCHEMAS = {
    "implicit": "name TEXT, quantity INTEGER",
    "indexed": "name TEXT UNIQUE, quantity INTEGER",
    "explicit": "id INTEGER PRIMARY KEY, name TEXT, quantity INTEGER",
}
METHODS = ("main-file-only", "backup-fresh-reader", "backup-pinned-reader", "vacuum-into")


def rows(connection):
    return {
        name: connection.execute(
            f"SELECT rowid, name, quantity FROM {name} ORDER BY name"
        ).fetchall()
        for name in SCHEMAS
    }


def logical_content(tables):
    return {name: [row[1:] for row in records] for name, records in tables.items()}


def initialize(writer):
    assert writer.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    writer.execute("PRAGMA wal_autocheckpoint=0")
    for table, schema in SCHEMAS.items():
        writer.execute(f"CREATE TABLE {table} ({schema})")
        writer.executemany(
            f"INSERT INTO {table} (rowid, name, quantity) VALUES (?, ?, ?)",
            [(1, "seed", 11), (5, "archived", 0), (30, "lamp", 3)],
        )
        writer.execute(f"DELETE FROM {table} WHERE name='archived'")
    writer.execute("CREATE TABLE retained_schema (payload BLOB)")
    writer.execute("INSERT INTO retained_schema VALUES (zeroblob(131072))")
    writer.execute("DELETE FROM retained_schema")
    writer.commit()
    assert writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone() == (0, 0, 0)


def observe(stage, writer, pinned, source, directory):
    with closing(sqlite3.connect(source, timeout=1)) as fresh:
        expected = rows(fresh)
        snapshots = {}
        for method in METHODS:
            if method == "backup-pinned-reader" and not pinned.in_transaction:
                continue
            output = directory / f"{stage}-{method}.db"
            if method == "main-file-only":
                shutil.copyfile(source, output)
            elif method == "vacuum-into":
                fresh.execute("VACUUM INTO ?", (str(output),))
            else:
                with closing(sqlite3.connect(output, timeout=1)) as target:
                    reader = pinned if method == "backup-pinned-reader" else fresh
                    reader.backup(target)
            with closing(sqlite3.connect(output, timeout=1)) as restored:
                integrity = restored.execute("PRAGMA integrity_check").fetchone()[0]
                recovered = rows(restored)
            snapshots[method] = {
                "integrity": integrity,
                "logical_match": logical_content(recovered) == logical_content(expected),
                "identity_match": {table: recovered[table] == expected[table] for table in SCHEMAS},
                "rows": recovered,
                "file_bytes": output.stat().st_size,
            }
        return {
            "fresh_rows": expected,
            "pinned_rows": rows(pinned) if pinned.in_transaction else None,
            "writer_rows": rows(writer),
            "wal_bytes": source.with_name(source.name + "-wal").stat().st_size,
            "snapshots": snapshots,
        }


def run():
    with TemporaryDirectory(prefix="vu-sqlite-snapshot-") as name:
        directory = Path(name)
        source = directory / "live.db"
        with closing(sqlite3.connect(source, timeout=1)) as writer:
            initialize(writer)
            with closing(sqlite3.connect(source, timeout=1)) as pinned:
                pinned.execute("BEGIN")
                rows(pinned)  # Establish the reader's snapshot before the write.
                writer.execute("BEGIN IMMEDIATE")
                for table in SCHEMAS:
                    writer.execute(f"UPDATE {table} SET quantity=12 WHERE name='seed'")
                    writer.execute(
                        f"INSERT INTO {table} (rowid, name, quantity) VALUES (100, 'glove', 4)"
                    )
                stages = {"before-commit": observe("before-commit", writer, pinned, source, directory)}
                writer.commit()
                stages["after-commit"] = observe("after-commit", writer, pinned, source, directory)
                compaction = compare_compaction(source, directory)
                pinned.rollback()
                checkpoint = writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                assert checkpoint == (0, 0, 0), checkpoint
                stages["after-checkpoint"] = observe("after-checkpoint", writer, pinned, source, directory)
            source_id = writer.execute("SELECT sqlite_source_id()").fetchone()[0]
        incremental = compare_incremental(directory)
    return {"python": sys.version.split()[0], "sqlite": sqlite3.sqlite_version,
            "sqlite_source_id": source_id, "stages": stages, "compaction": compaction,
            "incremental": incremental}


def compare_compaction(source, directory):
    """After finding a stale byte copy, ask whether a smaller live copy keeps row identity."""
    results = {}
    with closing(sqlite3.connect(source, timeout=1)) as reader:
        expected = rows(reader)
        for method in ("backup", "vacuum-into", "backup-then-vacuum"):
            output = directory / f"compact-{method}.db"
            if method == "vacuum-into":
                reader.execute("VACUUM INTO ?", (str(output),))
            else:
                with closing(sqlite3.connect(output, timeout=1)) as target:
                    reader.backup(target)
                    if method == "backup-then-vacuum":
                        target.execute("VACUUM")
            with closing(sqlite3.connect(output, timeout=1)) as target:
                recovered = rows(target)
                results[method] = {
                    "integrity": target.execute("PRAGMA integrity_check").fetchone()[0],
                    "logical_match": logical_content(recovered) == logical_content(expected),
                    "identity_match": {table: recovered[table] == expected[table] for table in SCHEMAS},
                    "rows": recovered,
                    "file_bytes": output.stat().st_size,
                }
    return results


def compare_incremental(directory):
    """Reuse the reader-state distinction while a copy is already in progress."""
    results = {}
    for pinned in (False, True):
        source = directory / f"incremental-source-{pinned}.db"
        destination = directory / f"incremental-copy-{pinned}.db"
        with closing(sqlite3.connect(source, timeout=1)) as writer:
            initialize(writer)
            with closing(sqlite3.connect(source, timeout=1)) as reader:
                if pinned:
                    reader.execute("BEGIN")
                initial = rows(reader)
                remaining_pages = []

                def after_step(status, remaining, total):
                    if not remaining_pages:
                        assert status == sqlite3.SQLITE_OK and remaining < total
                        writer.execute("UPDATE explicit SET quantity=12 WHERE name='seed'")
                        writer.commit()
                    remaining_pages.append(remaining)

                with closing(sqlite3.connect(destination, timeout=1)) as target:
                    reader.backup(target, pages=1, progress=after_step)
                    copied = rows(target)
                results["pinned" if pinned else "fresh"] = {
                    "matches_start": copied == initial,
                    "matches_completed_commit": copied == rows(writer),
                    "steps": len(remaining_pages),
                    "remaining_pages": remaining_pages,
                }
    return results


def find_candidates(result):
    """Locate cases where file integrity or logical content hides a difference."""
    candidates = []
    for stage, observation in result["stages"].items():
        for method, snapshot in observation["snapshots"].items():
            if snapshot["integrity"] == "ok" and not snapshot["logical_match"]:
                candidates.append({"stage": stage, "method": method, "distinction": "stale-content"})
            if snapshot["logical_match"]:
                for table, same in snapshot["identity_match"].items():
                    if not same:
                        candidates.append({"stage": stage, "method": method,
                                           "table": table, "distinction": "changed-row-identity"})
    for method, snapshot in result["compaction"].items():
        if snapshot["logical_match"]:
            for table, same in snapshot["identity_match"].items():
                if not same:
                    candidates.append({"stage": "compaction", "method": method,
                                       "table": table, "distinction": "changed-row-identity"})
    return candidates


if __name__ == "__main__":
    observation = run()
    observation["candidates"] = find_candidates(observation)
    print(json.dumps(observation, indent=2))

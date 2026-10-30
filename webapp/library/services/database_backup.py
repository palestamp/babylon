"""Integrity checks and restores of the SQLite database from a standalone backup file."""

from __future__ import annotations

import os
import shutil
import sqlite3
from pathlib import Path


class BackupError(Exception):
    pass


def integrity_check(path: str | Path) -> list[str]:
    """Problems found by `PRAGMA integrity_check` and `foreign_key_check`; empty when the file is healthy."""
    path = Path(path)
    if not path.is_file():
        return [f"{path} does not exist"]
    # mode=ro: never create or modify the file we are inspecting
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    problems: list[str] = []
    try:
        problems += [row[0] for row in conn.execute("PRAGMA integrity_check") if row[0] != "ok"]
        problems += [f"foreign key violation: {tuple(row)}" for row in conn.execute("PRAGMA foreign_key_check")]
    except sqlite3.DatabaseError as exc:
        problems.append(str(exc))
    finally:
        conn.close()
    return problems


def restore_backup(backup: str | Path, target: str | Path) -> Path | None:
    """Replace `target` with `backup` (after verifying it). Returns the path the old database was moved to.

    The old file is kept next to the target as `<name>.before-restore`, so a restore never destroys data.
    Stop the app first: a running process would keep the replaced file open.
    """
    backup, target = Path(backup), Path(target)
    problems = integrity_check(backup)
    if problems:
        raise BackupError("backup is not healthy: " + "; ".join(problems))
    target.parent.mkdir(parents=True, exist_ok=True)
    moved = None
    if target.exists():
        moved = target.with_name(target.name + ".before-restore")
        os.replace(target, moved)
    for suffix in ("-wal", "-shm"):  # leftovers of the old database would corrupt the restored one
        target.with_name(target.name + suffix).unlink(missing_ok=True)
    partial = target.with_name(target.name + ".restoring")
    shutil.copyfile(backup, partial)
    os.replace(partial, target)
    return moved

"""Online backups, integrity checks and restores of the SQLite database.

Backups use SQLite's backup API, which is safe while the app is writing (WAL mode). Each backup is a
single standalone file; it is integrity-checked before being kept.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

BACKUP_PREFIX = "db-"
BACKUP_SUFFIX = ".sqlite3"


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


def list_backups(directory: str | Path) -> list[Path]:
    """Backups in `directory`, oldest first (names embed a sortable timestamp)."""
    return sorted(Path(directory).glob(f"{BACKUP_PREFIX}*{BACKUP_SUFFIX}"))


def create_backup(source: str | Path, directory: str | Path, keep: int = 14) -> Path:
    """Copy `source` into `directory` with the SQLite backup API; prune to the newest `keep` backups."""
    source, directory = Path(source), Path(directory)
    if not source.is_file():
        raise BackupError(f"{source} does not exist")
    if keep < 1:
        raise BackupError("keep must be at least 1")
    directory.mkdir(parents=True, exist_ok=True)
    final = directory / f"{BACKUP_PREFIX}{datetime.now():%Y%m%d-%H%M%S}{BACKUP_SUFFIX}"
    partial = final.with_name(final.name + ".partial")  # never matches list_backups
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    try:
        dst = sqlite3.connect(partial)
        try:
            src.backup(dst)
        finally:
            dst.close()
    except sqlite3.Error as exc:
        partial.unlink(missing_ok=True)
        raise BackupError(f"backup failed: {exc}") from exc
    finally:
        src.close()
    problems = integrity_check(partial)
    if problems:
        partial.unlink(missing_ok=True)
        raise BackupError("backup failed its integrity check: " + "; ".join(problems))
    os.replace(partial, final)
    for old in list_backups(directory)[:-keep]:
        old.unlink()
    return final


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

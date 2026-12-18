"""Persistent application data locations and Windows legacy-data migration."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import uuid

DATABASE_NAME = "reference_hub.sqlite3"


def backup_database_file(path: Path) -> Path:
    """Create and validate a consistent SQLite snapshot before changing its schema."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = path.with_name(f"{path.stem}.backup-{stamp}-{uuid.uuid4().hex}.sqlite3")
    created = False
    try:
        with backup.open("xb"):
            created = True
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as source:
            with closing(sqlite3.connect(backup)) as snapshot:
                source.backup(snapshot)
                if snapshot.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                    raise OSError(f"Database backup failed validation: {backup}")
    except Exception:
        if created:
            backup.unlink(missing_ok=True)
        raise
    return backup


def app_data_dir() -> Path:
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA")
        candidate = Path(local).expanduser() if local else None
        base = candidate if candidate and candidate.is_absolute() else Path.home() / "AppData" / "Local"
    else:
        xdg_home = os.environ.get("XDG_DATA_HOME")
        candidate = Path(xdg_home).expanduser() if xdg_home else None
        base = candidate if candidate and candidate.is_absolute() else Path.home() / ".local" / "share"
    return base / "Reference Hub"


def prepare_app_data_dir() -> Path:
    """Move legacy Windows data only after making a separate, consistent backup."""
    destination = app_data_dir()
    if sys.platform != "win32" or (destination / DATABASE_NAME).exists():
        return destination
    # Earlier releases used the Linux location on every platform.
    xdg_home = os.environ.get("XDG_DATA_HOME")
    legacy_base = Path(xdg_home).expanduser() if xdg_home else Path.home() / ".local" / "share"
    legacy = legacy_base / "Reference Hub"
    source_db = legacy / DATABASE_NAME
    if not source_db.is_file() or legacy.resolve() == destination.resolve():
        return destination
    if destination.exists() and any(destination.iterdir()):
        raise OSError(f"Cannot migrate Reference Hub data into nonempty directory {destination}. "
                      f"Your original data is still in {legacy}.")

    destination.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = Path(tempfile.mkdtemp(prefix=f"Reference Hub backup-{stamp}-", dir=legacy.parent))

    def ignore_database(directory: str, names: list[str]) -> set[str]:
        if Path(directory) == legacy:
            return {name for name in names if name in
                    {DATABASE_NAME, DATABASE_NAME + "-wal", DATABASE_NAME + "-shm", DATABASE_NAME + "-journal"}}
        return set()

    # Keep the original intact. SQLite's backup API also includes committed WAL data.
    shutil.copytree(legacy, backup, dirs_exist_ok=True, ignore=ignore_database)
    with closing(sqlite3.connect(source_db.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(backup / DATABASE_NAME)) as snapshot:
            source.backup(snapshot)
            if snapshot.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise OSError(f"Database backup failed validation: {backup}")

    staging = Path(tempfile.mkdtemp(prefix="Reference Hub migration-", dir=destination.parent))
    try:
        shutil.copytree(backup, staging, dirs_exist_ok=True)
        if destination.exists():
            destination.rmdir()
        staging.rename(destination)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    return destination

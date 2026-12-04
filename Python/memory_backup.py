# SPDX-License-Identifier: AGPL-3.0-only
"""Campaign SQLite snapshots and offline, non-overwriting recovery."""
import argparse
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from datetime import date
from pathlib import Path

from memory_retrieval import setting_int


def retention():
    return setting_int("CIRCE_BACKUP_KEEP", 0, 0, 3650)


def daily_snapshots(folder):
    snapshots = []
    for path in folder.glob("campaign-*.sqlite3"):
        match = re.fullmatch(r"campaign-(\d{4}-\d{2}-\d{2})\.sqlite3", path.name)
        if not match or path.is_symlink() or not path.is_file():
            continue
        try:
            day = date.fromisoformat(match[1])
        except ValueError:
            continue
        if day <= date.today():
            snapshots.append((day, path))
    return [path for _, path in sorted(snapshots, reverse=True)]


def sidecars(path):
    return [Path(str(path) + suffix) for suffix in ("-wal", "-shm", "-journal")]


def verify_snapshot(path):
    path = path.resolve(strict=True)
    if any(sidecar.exists() for sidecar in sidecars(path)):
        raise ValueError(f"Snapshot is not standalone: {path}")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        checks = [row[0] for row in db.execute("PRAGMA quick_check")]
        if checks != ["ok"]:
            raise ValueError(f"SQLite integrity check failed for {path}: {'; '.join(checks[:5])}")
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "turns" in tables:
            columns = {row[1] for row in db.execute("PRAGMA table_info(turns)")}
            if {"id", "campaign", "player", "gm"} <= columns:
                return db.execute("SELECT count(*) FROM turns").fetchone()[0]
        elif "entities" in tables:
            # An early or partially initialized campaign may have entities before it has transcripts.
            columns = {row[1] for row in db.execute("PRAGMA table_info(entities)")}
            if {"id", "campaign", "category", "name", "updated"} <= columns:
                return 0
        raise ValueError(f"Not a Circe campaign snapshot: {path}")


def copy_database(source, destination, *, standalone=False):
    """Use SQLite's backup API, then verify before publishing at a new path."""
    source = source.resolve(strict=True)
    destination = destination.absolute()
    if destination.exists() or destination.is_symlink() or any(
        p.exists() or p.is_symlink() for p in sidecars(destination)
    ):
        raise FileExistsError(f"Recovery destination already exists: {destination}")
    if standalone:
        verify_snapshot(source)
    mode = "?mode=ro&immutable=1" if standalone else "?mode=ro"
    descriptor, name = tempfile.mkstemp(prefix=".campaign-", suffix=".tmp", dir=destination.parent)
    os.close(descriptor)
    temporary = Path(name)
    try:
        with closing(sqlite3.connect(source.as_uri() + mode, uri=True)) as original:
            with closing(sqlite3.connect(temporary)) as target:
                original.backup(target)
                target.execute("PRAGMA journal_mode=DELETE")
        count = verify_snapshot(temporary)
        # Exclusive reservation protects existing files on Windows and POSIX.
        with destination.open("xb"):
            pass
        try:
            temporary.replace(destination)
        except OSError:
            destination.unlink()
            raise
        return count
    finally:
        temporary.unlink(missing_ok=True)


def startup_backups(database, folder):
    baseline = database.with_name("circe-campaign.before-v4.sqlite3")
    if not baseline.exists():
        copy_database(database, baseline)
    folder.mkdir(exist_ok=True)
    daily = folder / f"campaign-{date.today().isoformat()}.sqlite3"
    if not daily.exists():
        copy_database(database, daily)
    verify_snapshot(daily)
    keep = retention()
    if keep:
        for old in daily_snapshots(folder)[keep:]:
            old.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="action", required=True)
    verify = subcommands.add_parser("verify")
    verify.add_argument("snapshot", type=Path)
    recover = subcommands.add_parser("recover")
    recover.add_argument("snapshot", type=Path)
    recover.add_argument("destination", type=Path)
    arguments = parser.parse_args()
    try:
        if arguments.action == "verify":
            print(f"Verified snapshot with {verify_snapshot(arguments.snapshot)} saved exchanges.")
        else:
            count = copy_database(arguments.snapshot, arguments.destination, standalone=True)
            print(f"Recovered {count} saved exchanges to {arguments.destination}.")
    except (OSError, sqlite3.Error, ValueError) as error:
        parser.exit(1, f"SQLite recovery check failed: {error}\n")


if __name__ == "__main__":
    main()

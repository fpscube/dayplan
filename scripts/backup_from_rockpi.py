#!/usr/bin/env python3
"""Download, verify, and retain Dayplan snapshots over the local HTTP API."""

import hashlib
import json
import os
import re
import shutil
import sqlite3
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path


API_ROOT = os.environ.get("DAYPLAN_BACKUP_API", "http://dayplan.local:5000").rstrip("/")
BACKUP_DIR = Path(os.environ.get("DAYPLAN_BACKUP_DIR", str(Path.home() / "dayplan-backups")))
NAME_PATTERN = re.compile(r"dayplan-[0-9]{8}T[0-9]{6}Z-[0-9a-f]{8}\.sqlite3\Z")
HASH_PATTERN = re.compile(r"[0-9a-f]{64}\Z")


def request(url: str, data: bytes | None = None, headers: dict[str, str] | None = None):
    req = urllib.request.Request(url, data=data, headers=headers or {}, method="POST")
    return urllib.request.urlopen(req, timeout=60)


def verify_sqlite(path: Path) -> None:
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
        result = db.execute("PRAGMA quick_check").fetchone()
        if not result or result[0] != "ok":
            raise RuntimeError(f"SQLite quick_check failed: {result}")
        db.execute("SELECT 1 FROM tasks LIMIT 1").fetchone()


def prune_backups() -> None:
    now = datetime.now(timezone.utc)
    recent_cutoff = now - timedelta(hours=48)
    daily_cutoff = now - timedelta(days=30)
    by_day: dict[str, Path] = {}
    for path in sorted(BACKUP_DIR.glob("dayplan-*.sqlite3"), key=lambda item: item.stat().st_mtime, reverse=True):
        modified = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
        if modified >= recent_cutoff:
            continue
        if modified < daily_cutoff:
            path.unlink()
            continue
        day = modified.date().isoformat()
        if day in by_day:
            path.unlink()
        else:
            by_day[day] = path


def main() -> None:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    BACKUP_DIR.chmod(0o700)
    partial = BACKUP_DIR / ".dayplan-download.part"
    digest = hashlib.sha256()

    with request(f"{API_ROOT}/api/backups/snapshot") as response:
        snapshot_id = response.headers.get("X-Dayplan-Backup-Id", "")
        expected_digest = response.headers.get("X-Dayplan-Backup-SHA256", "")
        if not NAME_PATTERN.fullmatch(snapshot_id) or not HASH_PATTERN.fullmatch(expected_digest):
            raise RuntimeError("The Rock Pi returned invalid backup metadata")
        with partial.open("wb") as output:
            os.chmod(partial, 0o600)
            while chunk := response.read(1024 * 1024):
                output.write(chunk)
                digest.update(chunk)
            output.flush()
            os.fsync(output.fileno())

    if digest.hexdigest() != expected_digest:
        partial.unlink(missing_ok=True)
        raise RuntimeError("Downloaded backup SHA256 does not match")
    verify_sqlite(partial)

    final_path = BACKUP_DIR / snapshot_id
    os.replace(partial, final_path)
    confirm_body = json.dumps({"snapshot_id": snapshot_id, "sha256": expected_digest}).encode()
    with request(
        f"{API_ROOT}/api/backups/confirm",
        data=confirm_body,
        headers={"Content-Type": "application/json"},
    ) as response:
        result = json.load(response)
        if result.get("status") != "confirmed":
            raise RuntimeError(f"Rock Pi did not confirm backup: {result}")

    prune_backups()
    print(f"Backup saved and confirmed: {final_path}")


if __name__ == "__main__":
    main()

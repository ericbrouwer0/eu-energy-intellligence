"""One writer, immutable readers. Retain snapshots until an offline maintenance window."""

import fcntl
import json
import os
import shutil
from contextlib import contextmanager
from datetime import UTC, datetime
from uuid import uuid4

from gridlens.storage.database import initialize


def manifest(settings):
    return json.loads((settings.data_dir / "manifest.json").read_text())


@contextmanager
def writer(settings, mode):
    root = settings.data_dir
    root.mkdir(parents=True, exist_ok=True)
    with (root / "writer.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("Another ingestion is running") from None
        staging = root / f"staging-{uuid4().hex}.duckdb"
        if (root / "manifest.json").exists():
            previous = manifest(settings)
            if previous["mode"] != mode:
                raise ValueError("Use a separate data directory when changing data mode")
            shutil.copyfile(root / previous["file"], staging)
        con = initialize(staging)
        try:
            yield con
            count = con.execute("SELECT count(*) FROM core.observations").fetchone()[0]
            if not count:
                raise ValueError("Cannot publish an empty snapshot")
            con.execute("CHECKPOINT")
            con.close()
            name = f"snapshot-{uuid4().hex}.duckdb"
            staging.rename(root / name)
            with (root / name).open("rb") as f:
                os.fsync(f.fileno())
            temp = root / "manifest.tmp"
            temp.write_text(
                json.dumps(
                    {
                        "file": name,
                        "mode": mode,
                        "records": count,
                        "published_at": datetime.now(UTC).isoformat(),
                    }
                )
            )
            with temp.open("rb") as f:
                os.fsync(f.fileno())
            os.replace(temp, root / "manifest.json")
            fd = os.open(root, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            con.close()
            staging.unlink(missing_ok=True)
            fcntl.flock(lock, fcntl.LOCK_UN)

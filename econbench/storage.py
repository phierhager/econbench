"""Small durable job registry: SQLite metadata, atomically published result files."""

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


class Store:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with self.connect() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, status TEXT, created_at TEXT, updated_at TEXT, config TEXT, progress TEXT, error TEXT, owner TEXT)"
            )
            columns = {r[1] for r in db.execute("PRAGMA table_info(jobs)")}
            if "owner" not in columns:
                db.execute("ALTER TABLE jobs ADD COLUMN owner TEXT")
            # An interrupted process must never leave a run appearing active forever.
            db.execute(
                "UPDATE jobs SET status='interrupted', error='Server stopped before this run completed. Start a new run with the saved configuration.' WHERE status IN ('queued','running','cancelling')"
            )

    def connect(self):
        return sqlite3.connect(self.directory / "experiments.sqlite3", timeout=30)

    def create(self, config, owner=None):
        job_id = uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        with self.lock, self.connect() as db:
            db.execute(
                "INSERT INTO jobs (id,status,created_at,updated_at,config,progress,error,owner) VALUES (?,?,?,?,?,?,?,?)",
                (
                    job_id,
                    "queued",
                    now,
                    now,
                    json.dumps(config),
                    json.dumps(
                        {
                            "completed": 0,
                            "total": config["periods"] * len(config["seeds"]),
                        }
                    ),
                    None,
                    owner,
                ),
            )
        return job_id

    def update(self, job_id, **values):
        allowed = {"status", "progress", "error"}
        if not values or not set(values) <= allowed:
            raise ValueError("Invalid job fields")
        if "progress" in values:
            values["progress"] = json.dumps(values["progress"])
        values["updated_at"] = datetime.now(timezone.utc).isoformat()
        with self.lock, self.connect() as db:
            db.execute(
                "UPDATE jobs SET "
                + ", ".join(f"{k}=?" for k in values)
                + " WHERE id=?",
                (*values.values(), job_id),
            )

    def get(self, job_id, with_result=True):
        with self.connect() as db:
            db.row_factory = sqlite3.Row
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        for key in ("config", "progress"):
            result[key] = json.loads(result[key])
        if with_result and result["status"] == "completed":
            result["result"] = json.loads(
                (self.directory / f"{job_id}.json").read_text()
            )
        return result

    def list(self, owner=None):
        with self.connect() as db:
            if owner is None:
                rows = db.execute(
                    "SELECT id FROM jobs ORDER BY created_at DESC LIMIT 200"
                )
            else:
                rows = db.execute(
                    "SELECT id FROM jobs WHERE owner=? OR owner IS NULL ORDER BY created_at DESC LIMIT 200",
                    (owner,),
                )
            ids = [r[0] for r in rows]
        return [self.get(i, with_result=False) for i in ids]

    def save_result(self, job_id, result):
        data = json.dumps(result, allow_nan=False, separators=(",", ":"))
        target = self.directory / f"{job_id}.json"
        temp = target.with_suffix(".tmp")
        descriptor = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        temp.replace(target)
        self.update(job_id, status="completed")

import json
import sqlite3
from datetime import datetime, timezone

from hawkeye.settings import DATA, AppError


def connect():
    con = sqlite3.connect(DATA / "hawkeye.sqlite", timeout=15)
    con.row_factory = sqlite3.Row
    return con


def init():
    DATA.mkdir(parents=True, exist_ok=True)
    with connect() as con:
        con.execute("CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, body TEXT NOT NULL)")
        for row in con.execute("SELECT id, body FROM jobs").fetchall():
            job = json.loads(row["body"])
            if job["status"] in {"uploading", "queued", "processing"}:
                job.update(status="failed", error={"code": "INTERRUPTED", "message": "Processing stopped when Hawkeye closed. Retry analysis, or upload again if preparation was interrupted."})
                con.execute("UPDATE jobs SET body=? WHERE id=?", (json.dumps(job), row["id"]))


def all_jobs():
    with connect() as con:
        return sorted([json.loads(row["body"]) for row in con.execute("SELECT body FROM jobs")], key=lambda j: j["created_at"], reverse=True)


def get(job_id):
    with connect() as con:
        row = con.execute("SELECT body FROM jobs WHERE id=?", (job_id,)).fetchone()
    if row is None:
        raise AppError("CLIP_NOT_FOUND", "This clip is no longer available. Refresh the library.", 404)
    return json.loads(row["body"])


def create(job_id, name, source):
    job = {"id": job_id, "name": name, "source": source, "created_at": datetime.now(timezone.utc).isoformat(),
           "status": "uploading", "progress": 0, "error": None, "tracks": 0}
    with connect() as con:
        con.execute("INSERT INTO jobs VALUES (?,?)", (job_id, json.dumps(job)))
    return job


def update(job_id, **fields):
    with connect() as con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT body FROM jobs WHERE id=?", (job_id,)).fetchone()
        job = json.loads(row["body"])
        job.update(fields)
        con.execute("UPDATE jobs SET body=? WHERE id=?", (json.dumps(job), job_id))
    return job

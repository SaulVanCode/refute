"""Refute — conjecture refutation server."""

import asyncio
import json
import os
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from pipeline import run_pipeline

DB_PATH = os.environ.get("DB_PATH", "refute.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS conjectures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    author TEXT DEFAULT 'anonymous',
    submitted_at TEXT,
    status TEXT DEFAULT 'pending',
    level_reached INTEGER DEFAULT 0,
    refuted_at_level INTEGER,
    refutation_reason TEXT,
    level_results TEXT DEFAULT '[]',
    attack_prompt TEXT,
    created_at TEXT
);
"""


def db_connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def run_migrations():
    with db_connect() as conn:
        conn.executescript(SCHEMA)


# Track background tasks so they don't get GC'd
_background_tasks: set[asyncio.Task] = set()


@asynccontextmanager
async def lifespan(app: FastAPI):
    run_migrations()
    yield
    for task in _background_tasks:
        task.cancel()


app = FastAPI(title="Refute", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------
class SubmitRequest(BaseModel):
    text: str
    author: str = "anonymous"


class SubmitResponse(BaseModel):
    id: int
    status: str = "pending"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
LEVEL_NAMES = {0: "Parsing", 1: "Triviality", 2: "Duplicate", 3: "Counterexample", 4: "Semantic Attack"}


def serialize_conjecture(row):
    d = dict(row)
    # Parse level_results JSON string
    raw_levels = json.loads(d.pop("level_results", "[]") or "[]")
    levels = []
    for lr in raw_levels:
        lvl = lr.get("level", len(levels))
        passed = not (
            lr.get("is_trivial", False) or
            lr.get("is_duplicate", False) or
            lr.get("counterexample_found", False) or
            lr.get("attack_successful", False) or
            (lvl == 0 and not lr.get("is_valid", True))
        )
        reason = lr.get("reason") or lr.get("argument") or lr.get("proof_sketch") or ""
        levels.append({"level": lvl, "name": LEVEL_NAMES.get(lvl, f"L{lvl}"), "passed": passed, "reason": reason})
    d["levels"] = levels
    return d


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------
@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/api/submit")
async def submit_conjecture(req: SubmitRequest):
    text = req.text.strip()
    if not text:
        raise HTTPException(400, "Conjecture text is required")

    now = datetime.now(timezone.utc).isoformat()

    def _insert():
        with db_connect() as conn:
            cur = conn.execute(
                "INSERT INTO conjectures (text, author, submitted_at, created_at) VALUES (?, ?, ?, ?)",
                (text, req.author or "anonymous", now, now),
            )
            return cur.lastrowid

    conjecture_id = await asyncio.to_thread(_insert)

    # Run pipeline in background
    task = asyncio.create_task(run_pipeline(conjecture_id, text))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)

    return {"id": conjecture_id, "status": "pending"}


@app.get("/api/conjecture/{conjecture_id}")
async def get_conjecture(conjecture_id: int):
    def _fetch():
        with db_connect() as conn:
            return conn.execute(
                "SELECT * FROM conjectures WHERE id = ?", (conjecture_id,)
            ).fetchone()

    row = await asyncio.to_thread(_fetch)
    if not row:
        raise HTTPException(404, "Conjecture not found")
    return serialize_conjecture(row)


@app.get("/api/conjectures")
async def list_conjectures():
    def _fetch():
        with db_connect() as conn:
            return conn.execute(
                "SELECT * FROM conjectures ORDER BY level_reached DESC, created_at DESC"
            ).fetchall()

    rows = await asyncio.to_thread(_fetch)
    return [serialize_conjecture(r) for r in rows]


@app.get("/api/conjectures/open")
async def list_open_conjectures():
    def _fetch():
        with db_connect() as conn:
            return conn.execute(
                "SELECT * FROM conjectures WHERE status = 'survived' ORDER BY created_at DESC"
            ).fetchall()

    rows = await asyncio.to_thread(_fetch)
    return [serialize_conjecture(r) for r in rows]


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)

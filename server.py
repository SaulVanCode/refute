"""Refute — conjecture refutation server."""

import asyncio
import json
import os
from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from pipeline import run_pipeline

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://user:pass@localhost:5432/refute")

SCHEMA = """
CREATE TABLE IF NOT EXISTS conjectures (
    id SERIAL PRIMARY KEY,
    text TEXT NOT NULL,
    author TEXT DEFAULT 'anonymous',
    submitted_at TIMESTAMPTZ DEFAULT NOW(),
    status TEXT DEFAULT 'pending',
    level_reached INT DEFAULT 0,
    refuted_at_level INT,
    refutation_reason TEXT,
    level_results JSONB DEFAULT '[]',
    attack_prompt TEXT,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
"""


def run_migrations():
    with psycopg.connect(DATABASE_URL) as conn:
        conn.execute(SCHEMA)


# Track background tasks so they don't get GC'd
_background_tasks: set[asyncio.Task] = set()


@asynccontextmanager
async def lifespan(app: FastAPI):
    run_migrations()
    yield
    # Cancel any running tasks on shutdown
    for task in _background_tasks:
        task.cancel()


app = FastAPI(title="Refute", lifespan=lifespan)


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------
class SubmitRequest(BaseModel):
    text: str
    author: str = "anonymous"


class SubmitResponse(BaseModel):
    job_id: int
    status: str = "pending"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def db_connect():
    return psycopg.connect(DATABASE_URL)


def row_to_dict(row, columns):
    return dict(zip(columns, row))


CONJECTURE_COLS = [
    "id", "text", "author", "submitted_at", "status",
    "level_reached", "refuted_at_level", "refutation_reason",
    "level_results", "attack_prompt", "created_at",
]


LEVEL_NAMES = {0: "Parsing", 1: "Triviality", 2: "Duplicate", 3: "Counterexample", 4: "Semantic Attack"}


def serialize_conjecture(row):
    d = row_to_dict(row, CONJECTURE_COLS)
    # Ensure timestamps are strings
    for k in ("submitted_at", "created_at"):
        if d[k] is not None:
            d[k] = d[k].isoformat()
    # Transform level_results into frontend-expected format
    raw_levels = d.pop("level_results", []) or []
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


@app.post("/api/submit", response_model=SubmitResponse)
async def submit_conjecture(req: SubmitRequest):
    text = req.text.strip()
    if not text:
        raise HTTPException(400, "Conjecture text is required")

    def _insert():
        with db_connect() as conn:
            row = conn.execute(
                "INSERT INTO conjectures (text, author) VALUES (%s, %s) RETURNING id",
                (text, req.author),
            ).fetchone()
            return row[0]

    conjecture_id = await asyncio.to_thread(_insert)

    # Run pipeline in background
    task = asyncio.create_task(run_pipeline(conjecture_id, text))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)

    return SubmitResponse(job_id=conjecture_id)


@app.get("/api/conjecture/{conjecture_id}")
async def get_conjecture(conjecture_id: int):
    def _fetch():
        with db_connect() as conn:
            return conn.execute(
                f"SELECT {', '.join(CONJECTURE_COLS)} FROM conjectures WHERE id = %s",
                (conjecture_id,),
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
                f"SELECT {', '.join(CONJECTURE_COLS)} FROM conjectures ORDER BY level_reached DESC, created_at DESC"
            ).fetchall()

    rows = await asyncio.to_thread(_fetch)
    return [serialize_conjecture(r) for r in rows]


@app.get("/api/conjectures/open")
async def list_open_conjectures():
    def _fetch():
        with db_connect() as conn:
            return conn.execute(
                f"SELECT {', '.join(CONJECTURE_COLS)} FROM conjectures WHERE status = 'survived' ORDER BY created_at DESC"
            ).fetchall()

    rows = await asyncio.to_thread(_fetch)
    return [serialize_conjecture(r) for r in rows]


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)

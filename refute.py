#!/usr/bin/env python3
"""
REFUTE — Open Conjecture Mining

Submit a conjecture. If it survives, you earn coins.
That's it. No UI. Just an API.

Usage:
    curl -X POST localhost:8000/submit \
         -H "Content-Type: application/json" \
         -d '{"text": "your conjecture", "miner": "your_name"}'

Response:
    {"id": 1, "status": "survived", "level": 4, "coins": 50, "reason": null}
    {"id": 2, "status": "refuted", "level": 1, "coins": 0, "reason": "This is Euclid's theorem"}

Leaderboard:
    curl localhost:8000/leaderboard

All conjectures:
    curl localhost:8000/conjectures
"""

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# ── Load .env ─────────────────────────────────────────────────────────
env_file = Path(__file__).resolve().parent / ".env"
if env_file.exists():
    for line in env_file.read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

import anthropic

MODEL = os.environ.get("LLM_MODEL", "claude-sonnet-4-20250514")
DB_PATH = os.environ.get("DB_PATH", "refute.db")

# ── Coin rewards per level survived ───────────────────────────────────
COINS = {0: 0, 1: 1, 2: 5, 3: 15, 4: 30, 5: 50}  # level: coins
# Level 5 = survived everything

SCHEMA = """
CREATE TABLE IF NOT EXISTS conjectures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    miner TEXT DEFAULT 'anon',
    status TEXT DEFAULT 'pending',
    level INTEGER DEFAULT 0,
    coins INTEGER DEFAULT 0,
    reason TEXT,
    levels_json TEXT DEFAULT '[]',
    attack_prompt TEXT,
    created_at TEXT
);

CREATE TABLE IF NOT EXISTS miners (
    name TEXT PRIMARY KEY,
    total_coins INTEGER DEFAULT 0,
    submissions INTEGER DEFAULT 0,
    survived INTEGER DEFAULT 0,
    best_level INTEGER DEFAULT 0
);
"""


# ── DB ────────────────────────────────────────────────────────────────
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


# ── Claude ────────────────────────────────────────────────────────────
def get_client():
    return anthropic.AsyncAnthropic(api_key=os.environ["ANTHROPIC_API_KEY"])


async def ask(prompt, system="You are a rigorous mathematician. Reply ONLY with valid JSON."):
    client = get_client()
    resp = await client.messages.create(
        model=MODEL, max_tokens=2048, system=system,
        messages=[{"role": "user", "content": prompt}],
    )
    text = resp.content[0].text.strip()
    # Extract JSON
    if "```" in text:
        for block in text.split("```"):
            block = block.strip()
            if block.startswith("json"):
                block = block[4:].strip()
            if block.startswith("{"):
                try:
                    return json.loads(block)
                except json.JSONDecodeError:
                    continue
    start, end = text.find("{"), text.rfind("}") + 1
    if start >= 0 and end > start:
        try:
            return json.loads(text[start:end])
        except json.JSONDecodeError:
            pass
    return {"error": text[:300]}


# ── Pipeline (inline, simple) ─────────────────────────────────────────

async def level_0(text):
    """Is it a real conjecture?"""
    r = await ask(f"""Is this a precise, falsifiable mathematical conjecture with clear variables and domain?

"{text}"

Reply JSON: {{"pass": bool, "reason": str}}""")
    return r.get("pass", False), r.get("reason", "")


async def level_1(text):
    """Is it trivial?"""
    r = await ask(f"""Is this conjecture trivially true/false, or provable in under 5 lines?

"{text}"

Reply JSON: {{"trivial": bool, "known_as": str_or_null, "reason": str}}""")
    return not r.get("trivial", True), r.get("reason", r.get("known_as", ""))


async def level_2(text):
    """Is it a known conjecture/theorem?"""
    r = await ask(f"""Is this equivalent to a known conjecture or theorem? If it's been proven, say so.

"{text}"

Reply JSON: {{"known": bool, "name": str_or_null, "reason": str}}""")
    return not r.get("known", True), r.get("reason", r.get("name", ""))


async def level_3(text):
    """Brute force counterexample search."""
    r = await ask(f"""Write a self-contained Python script (stdlib only + math/random) that searches for a counterexample to:

"{text}"

Print ONLY one JSON line: {{"found": bool, "counterexample": str_or_null, "n_tested": int, "reason": str}}""")

    # If ask() failed to parse, r might have error
    if "error" in r:
        return True, "Could not generate test code"

    # The response should be code, not JSON - re-ask with raw response
    code_resp = await get_client().messages.create(
        model=MODEL, max_tokens=2048,
        system="Write ONLY Python code. No markdown fences. No explanation.",
        messages=[{"role": "user", "content": f'Write a Python script to find counterexamples to: "{text}"\nPrint one JSON line: {{"found": bool, "counterexample": str_or_null, "n_tested": int, "reason": str}}'}],
    )
    code = code_resp.content[0].text.strip()
    if "```" in code:
        for block in code.split("```"):
            block = block.strip()
            if block.startswith("python"):
                block = block[6:].strip()
            if ("import" in block or "print" in block) and len(block) > 50:
                code = block
                break

    result = {"found": False, "reason": "no counterexample found"}
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write(code)
            tmp = f.name
        proc = await asyncio.to_thread(
            subprocess.run, [sys.executable, tmp],
            capture_output=True, text=True, timeout=30,
        )
        for line in reversed(proc.stdout.strip().split("\n")):
            if line.strip().startswith("{"):
                try:
                    result = json.loads(line.strip())
                    break
                except json.JSONDecodeError:
                    continue
    except subprocess.TimeoutExpired:
        result["reason"] = "30s timeout, no counterexample found"
    except Exception as e:
        result["reason"] = str(e)[:200]
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except Exception:
                pass

    return not result.get("found", False), result.get("reason", result.get("counterexample", ""))


async def level_4(text):
    """Deep semantic attack."""
    r = await ask(f"""This conjecture survived parsing, triviality, duplicate detection, and brute-force search. Try HARD to break it.

"{text}"

Consider: hidden assumptions, degenerate cases, asymptotic behavior, connections to known impossibilities.

Reply JSON: {{"broken": bool, "attack": str_or_null, "confidence": float, "reason": str}}""")
    return not r.get("broken", True), r.get("reason", r.get("attack", ""))


async def generate_prompt(text, results):
    r = await get_client().messages.create(
        model=MODEL, max_tokens=1024,
        system="Write a single prompt (no preamble) for stress-testing this conjecture in another AI.",
        messages=[{"role": "user", "content": f"Conjecture: {text}\n\nSurvived these levels:\n{json.dumps(results)[:2000]}\n\nWrite the attack prompt:"}],
    )
    return r.content[0].text.strip()


LEVELS = [
    (0, "parse", level_0),
    (1, "trivial", level_1),
    (2, "duplicate", level_2),
    (3, "counterexample", level_3),
    (4, "semantic", level_4),
]


async def run(cid, text):
    results = []
    final_level = 0

    for lvl, name, fn in LEVELS:
        try:
            passed, reason = await fn(text)
        except Exception as e:
            passed, reason = True, f"infra error: {str(e)[:100]}"

        results.append({"level": lvl, "name": name, "passed": passed, "reason": reason})
        final_level = lvl

        if not passed:
            coins = COINS.get(lvl, 0)
            with db() as conn:
                conn.execute(
                    "UPDATE conjectures SET status='refuted', level=?, coins=?, reason=?, levels_json=? WHERE id=?",
                    (lvl, coins, reason[:500], json.dumps(results), cid),
                )
            return {"status": "refuted", "level": lvl, "coins": coins, "reason": reason[:200]}

    # Survived all!
    coins = COINS[5]
    try:
        attack = await generate_prompt(text, results)
    except Exception:
        attack = f"Try to refute: {text}"

    with db() as conn:
        conn.execute(
            "UPDATE conjectures SET status='survived', level=5, coins=?, levels_json=?, attack_prompt=? WHERE id=?",
            (coins, json.dumps(results), attack, cid),
        )
    return {"status": "survived", "level": 5, "coins": coins, "reason": None}


# ── FastAPI ───────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app):
    with db() as conn:
        conn.executescript(SCHEMA)
    yield

app = FastAPI(title="REFUTE", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

_tasks: set[asyncio.Task] = set()


class Submit(BaseModel):
    text: str
    miner: str = "anon"


@app.post("/submit")
async def submit(req: Submit):
    text = req.text.strip()
    if not text:
        raise HTTPException(400, "empty")
    if len(text) > 2000:
        raise HTTPException(400, "max 2000 chars")

    now = datetime.now(timezone.utc).isoformat()
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO conjectures (text, miner, status, created_at) VALUES (?, ?, 'processing', ?)",
            (text, req.miner, now),
        )
        cid = cur.lastrowid
        # Ensure miner exists
        conn.execute(
            "INSERT OR IGNORE INTO miners (name) VALUES (?)", (req.miner,)
        )
        conn.execute(
            "UPDATE miners SET submissions = submissions + 1 WHERE name = ?", (req.miner,)
        )

    # Run pipeline
    result = await run(cid, text)

    # Update miner stats
    coins = result.get("coins", 0)
    with db() as conn:
        conn.execute(
            "UPDATE miners SET total_coins = total_coins + ?, best_level = MAX(best_level, ?) WHERE name = ?",
            (coins, result.get("level", 0), req.miner),
        )
        if result["status"] == "survived":
            conn.execute("UPDATE miners SET survived = survived + 1 WHERE name = ?", (req.miner,))

    return {
        "id": cid,
        "status": result["status"],
        "level": result["level"],
        "coins": coins,
        "reason": result.get("reason"),
    }


@app.get("/leaderboard")
async def leaderboard():
    with db() as conn:
        rows = conn.execute(
            "SELECT name, total_coins, submissions, survived, best_level FROM miners ORDER BY total_coins DESC LIMIT 50"
        ).fetchall()
    return [dict(r) for r in rows]


@app.get("/conjectures")
async def conjectures():
    with db() as conn:
        rows = conn.execute(
            "SELECT id, text, miner, status, level, coins, reason, created_at FROM conjectures ORDER BY coins DESC, id DESC LIMIT 100"
        ).fetchall()
    return [dict(r) for r in rows]


@app.get("/conjecture/{cid}")
async def conjecture(cid: int):
    with db() as conn:
        row = conn.execute("SELECT * FROM conjectures WHERE id = ?", (cid,)).fetchone()
    if not row:
        raise HTTPException(404)
    d = dict(row)
    d["levels"] = json.loads(d.pop("levels_json", "[]") or "[]")
    return d


@app.get("/stats")
async def stats():
    with db() as conn:
        total = conn.execute("SELECT COUNT(*) FROM conjectures").fetchone()[0]
        survived = conn.execute("SELECT COUNT(*) FROM conjectures WHERE status='survived'").fetchone()[0]
        refuted = conn.execute("SELECT COUNT(*) FROM conjectures WHERE status='refuted'").fetchone()[0]
        miners = conn.execute("SELECT COUNT(*) FROM miners").fetchone()[0]
        coins = conn.execute("SELECT SUM(total_coins) FROM miners").fetchone()[0] or 0
    return {
        "total_conjectures": total,
        "survived": survived,
        "refuted": refuted,
        "survival_rate": f"{survived/total*100:.1f}%" if total > 0 else "0%",
        "miners": miners,
        "total_coins_mined": coins,
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)

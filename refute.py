#!/usr/bin/env python3
"""
REFUTE — Local Conjecture Ledger

Runs on your 4090 via Ollama. No API costs. Just a ledger of conjectures
and their refutation results, ranked by how far they got.

Start:  python refute.py
Mine:   python miner.py
UI:     localhost:8000
"""

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import httpx
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

# ── Config ────────────────────────────────────────────────────────────
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "qwen2.5-coder:32b-instruct-q4_K_M")
DB_PATH = os.environ.get("DB_PATH", "refute.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS conjectures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    source TEXT DEFAULT 'manual',
    status TEXT DEFAULT 'pending',
    level INTEGER DEFAULT 0,
    reason TEXT,
    levels_json TEXT DEFAULT '[]',
    attack_prompt TEXT,
    created_at TEXT
);
"""


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


# ── Ollama ────────────────────────────────────────────────────────────
async def ask(prompt, system="You are a rigorous mathematician. Reply ONLY with valid JSON."):
    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.post(f"{OLLAMA_URL}/api/chat", json={
            "model": OLLAMA_MODEL,
            "stream": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
        })
        resp.raise_for_status()
        text = resp.json()["message"]["content"].strip()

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


async def ask_raw(prompt, system="You are a rigorous mathematician."):
    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.post(f"{OLLAMA_URL}/api/chat", json={
            "model": OLLAMA_MODEL,
            "stream": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
        })
        resp.raise_for_status()
        return resp.json()["message"]["content"].strip()


# ── Pipeline ──────────────────────────────────────────────────────────
async def level_0(text):
    r = await ask(f'Is this a precise, falsifiable mathematical conjecture with clear variables and domain?\n\n"{text}"\n\nReply JSON: {{"pass": bool, "reason": str}}')
    return r.get("pass", False), r.get("reason", str(r))


async def level_1(text):
    r = await ask(f'Is this conjecture trivially true/false, or provable in under 5 lines? Is it a known theorem?\n\n"{text}"\n\nReply JSON: {{"trivial": bool, "known_as": null, "reason": str}}')
    return not r.get("trivial", True), r.get("reason", r.get("known_as", str(r)))


async def level_2(text):
    r = await ask(f'Is this equivalent to a known conjecture or proven theorem?\n\n"{text}"\n\nReply JSON: {{"known": bool, "name": null, "reason": str}}')
    return not r.get("known", True), r.get("reason", r.get("name", str(r)))


async def level_3(text):
    code = await ask_raw(
        f'Write a self-contained Python script (stdlib + math/random only) that searches for a counterexample to:\n\n"{text}"\n\nPrint one JSON line: {{"found": bool, "counterexample": null, "n_tested": int, "reason": str}}\n\nWrite ONLY Python code, no markdown, no explanation.',
        system="Write ONLY Python code. No markdown fences."
    )
    if "```" in code:
        for block in code.split("```"):
            block = block.strip()
            if block.startswith("python"):
                block = block[6:].strip()
            if ("import" in block or "print" in block) and len(block) > 30:
                code = block
                break

    result = {"found": False, "reason": "no counterexample"}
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
        result["reason"] = "30s timeout, no counterexample"
    except Exception as e:
        result["reason"] = str(e)[:200]
    finally:
        if tmp:
            try: os.unlink(tmp)
            except: pass

    return not result.get("found", False), result.get("reason", "")


async def level_4(text):
    r = await ask(f'This conjecture survived parsing, triviality, duplicate detection, and brute-force counterexample search. Try HARD to break it.\n\n"{text}"\n\nConsider: hidden assumptions, degenerate cases, asymptotic behavior, known impossibilities.\n\nReply JSON: {{"broken": bool, "attack": null, "reason": str}}')
    return not r.get("broken", True), r.get("reason", r.get("attack", str(r)))


LEVELS = [(0, "parse", level_0), (1, "trivial", level_1), (2, "duplicate", level_2), (3, "counterexample", level_3), (4, "semantic", level_4)]


async def run(cid, text):
    results = []
    with db() as conn:
        conn.execute("UPDATE conjectures SET status='processing' WHERE id=?", (cid,))

    for lvl, name, fn in LEVELS:
        try:
            passed, reason = await fn(text)
        except Exception as e:
            passed, reason = True, f"error: {str(e)[:100]}"

        results.append({"level": lvl, "name": name, "passed": passed, "reason": reason[:300]})

        if not passed:
            with db() as conn:
                conn.execute(
                    "UPDATE conjectures SET status='refuted', level=?, reason=?, levels_json=? WHERE id=?",
                    (lvl, reason[:500], json.dumps(results), cid),
                )
            return {"status": "refuted", "level": lvl, "reason": reason[:200]}

    # Survived
    try:
        attack = await ask_raw(f"Write a prompt to stress-test this conjecture in another AI:\n\n{text}\n\nResults: {json.dumps(results)[:1500]}")
    except:
        attack = f"Try to refute: {text}"

    with db() as conn:
        conn.execute(
            "UPDATE conjectures SET status='survived', level=5, levels_json=?, attack_prompt=? WHERE id=?",
            (json.dumps(results), attack, cid),
        )
    return {"status": "survived", "level": 5, "reason": None}


# ── FastAPI ───────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app):
    with db() as conn:
        conn.executescript(SCHEMA)
    yield

app = FastAPI(title="REFUTE", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


class Submit(BaseModel):
    text: str
    source: str = "manual"


@app.post("/submit")
async def submit(req: Submit):
    text = req.text.strip()
    if not text:
        raise HTTPException(400, "empty")
    now = datetime.now(timezone.utc).isoformat()
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO conjectures (text, source, status, created_at) VALUES (?, ?, 'processing', ?)",
            (text, req.source, now),
        )
        cid = cur.lastrowid
    result = await run(cid, text)
    return {"id": cid, **result}


@app.get("/conjectures")
async def conjectures():
    with db() as conn:
        rows = conn.execute(
            "SELECT id, text, source, status, level, reason, created_at FROM conjectures ORDER BY level DESC, id DESC LIMIT 200"
        ).fetchall()
    return [dict(r) for r in rows]


@app.get("/conjecture/{cid}")
async def conjecture(cid: int):
    with db() as conn:
        row = conn.execute("SELECT * FROM conjectures WHERE id=?", (cid,)).fetchone()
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
        processing = conn.execute("SELECT COUNT(*) FROM conjectures WHERE status='processing'").fetchone()[0]
    return {"total": total, "survived": survived, "refuted": refuted, "processing": processing,
            "survival_rate": f"{survived/total*100:.1f}%" if total else "0%"}


# ── UI (single page, no Next.js needed) ──────────────────────────────
@app.get("/", response_class=HTMLResponse)
async def ui():
    return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>REFUTE</title>
<style>
  *{margin:0;padding:0;box-sizing:border-box}
  body{background:#0a0a0a;color:#e0e0e0;font-family:'JetBrains Mono',monospace;padding:2rem;max-width:900px;margin:0 auto}
  h1{font-size:3rem;font-weight:900;letter-spacing:0.1em;text-align:center;margin-bottom:0.5rem}
  .sub{text-align:center;color:#666;font-size:0.8rem;margin-bottom:2rem}
  .stats{display:flex;gap:2rem;justify-content:center;margin-bottom:2rem;font-size:0.85rem}
  .stat{text-align:center}.stat b{display:block;font-size:1.5rem}
  .survived b{color:#22c55e} .refuted b{color:#ef4444}
  form{margin-bottom:2rem}
  textarea{width:100%;background:#111;border:1px solid #333;color:#fff;padding:0.75rem;font-family:inherit;font-size:0.85rem;resize:vertical;min-height:80px}
  textarea:focus{outline:none;border-color:#555}
  button{width:100%;padding:0.75rem;background:#fff;color:#000;border:none;font-family:inherit;font-weight:700;font-size:0.85rem;cursor:pointer;letter-spacing:0.1em;margin-top:0.5rem}
  button:hover{background:#ccc}
  button:disabled{opacity:0.3;cursor:not-allowed}
  .row{border:1px solid #1a1a1a;padding:0.75rem;margin-bottom:0.25rem;display:flex;gap:1rem;align-items:flex-start;font-size:0.8rem}
  .row:hover{border-color:#333}
  .badge{font-weight:700;font-size:0.7rem;padding:2px 6px;flex-shrink:0;min-width:70px;text-align:center}
  .badge-survived{color:#22c55e;border:1px solid #22c55e}
  .badge-refuted{color:#ef4444;border:1px solid #333}
  .badge-processing{color:#eab308;border:1px solid #333}
  .lvl{color:#666;flex-shrink:0;width:20px;text-align:center}
  .txt{flex:1;color:#aaa;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .reason{color:#666;font-size:0.7rem;margin-top:4px;white-space:normal}
  .src{color:#444;font-size:0.7rem;flex-shrink:0}
  #result{margin:1rem 0;padding:0.75rem;font-size:0.85rem;display:none}
  .r-survived{background:#22c55e11;border:1px solid #22c55e;color:#22c55e}
  .r-refuted{background:#ef444411;border:1px solid #ef4444;color:#ef4444}
  .section{font-size:0.7rem;color:#444;letter-spacing:0.2em;text-transform:uppercase;margin:1.5rem 0 0.5rem;font-weight:700}
</style>
</head>
<body>
<h1>REFUTE</h1>
<p class="sub">submit a conjecture. we'll try to break it.</p>

<div class="stats" id="stats"></div>

<form id="form">
  <textarea id="text" placeholder="State your conjecture..." required></textarea>
  <button type="submit" id="btn">SUBMIT</button>
</form>
<div id="result"></div>

<div class="section">Ledger</div>
<div id="ledger"></div>

<script>
async function load() {
  const [stats, rows] = await Promise.all([
    fetch('/stats').then(r=>r.json()),
    fetch('/conjectures').then(r=>r.json())
  ]);
  document.getElementById('stats').innerHTML = `
    <div class="stat"><b>${stats.total}</b>total</div>
    <div class="stat survived"><b>${stats.survived}</b>survived</div>
    <div class="stat refuted"><b>${stats.refuted}</b>refuted</div>
    <div class="stat"><b>${stats.survival_rate}</b>rate</div>
  `;
  document.getElementById('ledger').innerHTML = rows.map(r => `
    <div class="row">
      <span class="lvl">L${r.level}</span>
      <span class="badge badge-${r.status}">${r.status.toUpperCase()}</span>
      <div style="flex:1;min-width:0">
        <div class="txt">${esc(r.text)}</div>
        ${r.reason ? '<div class="reason">' + esc(r.reason.slice(0,120)) + '</div>' : ''}
      </div>
      <span class="src">${r.source}</span>
    </div>
  `).join('');
}
function esc(s){return s?s.replace(/&/g,'&amp;').replace(/</g,'&lt;'):''}

document.getElementById('form').onsubmit = async (e) => {
  e.preventDefault();
  const btn = document.getElementById('btn');
  const res = document.getElementById('result');
  const text = document.getElementById('text').value.trim();
  if(!text) return;
  btn.disabled = true; btn.textContent = 'PROCESSING...';
  res.style.display = 'none';
  try {
    const r = await fetch('/submit', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({text, source:'manual'})});
    const d = await r.json();
    res.style.display = 'block';
    res.className = d.status === 'survived' ? 'r-survived' : 'r-refuted';
    res.textContent = d.status === 'survived'
      ? `SURVIVED all 5 levels!`
      : `REFUTED at L${d.level}: ${d.reason || ''}`;
    document.getElementById('text').value = '';
    load();
  } catch(err) { res.style.display='block'; res.className='r-refuted'; res.textContent=err.message; }
  btn.disabled = false; btn.textContent = 'SUBMIT';
};

load(); setInterval(load, 10000);
</script>
</body>
</html>"""


if __name__ == "__main__":
    import uvicorn
    print(f"\n  REFUTE — Local Conjecture Ledger")
    print(f"  Model: {OLLAMA_MODEL}")
    print(f"  UI: http://localhost:8000")
    print(f"  Submit: curl -X POST localhost:8000/submit -d '{{\"text\": \"...\"}}'")
    print()
    uvicorn.run(app, host="0.0.0.0", port=8000)

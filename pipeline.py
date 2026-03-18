"""Refutation pipeline — 5 levels of conjecture stress-testing."""

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import tempfile

import anthropic

MODEL = os.environ.get("LLM_MODEL", "claude-sonnet-4-20250514")
DB_PATH = os.environ.get("DB_PATH", "refute.db")


def get_client() -> anthropic.AsyncAnthropic:
    return anthropic.AsyncAnthropic(api_key=os.environ["ANTHROPIC_API_KEY"])


def _db_connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _update_db(conjecture_id: int, **fields):
    with _db_connect() as conn:
        sets = ", ".join(f"{k} = ?" for k in fields)
        vals = list(fields.values()) + [conjecture_id]
        conn.execute(f"UPDATE conjectures SET {sets} WHERE id = ?", vals)


async def update_db(conjecture_id: int, **fields):
    await asyncio.to_thread(_update_db, conjecture_id, **fields)


async def call_claude(prompt: str, system: str = "You are a rigorous mathematician.") -> str:
    client = get_client()
    resp = await client.messages.create(
        model=MODEL,
        max_tokens=2048,
        system=system,
        messages=[{"role": "user", "content": prompt}],
    )
    return resp.content[0].text


def extract_json(text: str) -> dict:
    """Extract JSON from Claude's response, handling markdown fences."""
    text = text.strip()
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
    start = text.find("{")
    end = text.rfind("}") + 1
    if start >= 0 and end > start:
        try:
            return json.loads(text[start:end])
        except json.JSONDecodeError:
            pass
    return {"error": "Failed to parse JSON", "raw": text[:500]}


async def append_level_result(conjecture_id: int, level: int, result: dict):
    def _do():
        with _db_connect() as conn:
            row = conn.execute(
                "SELECT level_results FROM conjectures WHERE id = ?", (conjecture_id,)
            ).fetchone()
            current = json.loads(row["level_results"] or "[]") if row else []
            current.append({"level": level, **result})
            conn.execute(
                "UPDATE conjectures SET level_results = ?, level_reached = ? WHERE id = ?",
                (json.dumps(current), level, conjecture_id),
            )
    await asyncio.to_thread(_do)


# ---------------------------------------------------------------------------
# Level 0 — Parsing
# ---------------------------------------------------------------------------
async def level_0_parse(text: str) -> tuple[bool, dict]:
    prompt = f"""Is the following a precise mathematical conjecture? Does it have clear variables, quantifiers, and domain?

Conjecture: {text}

Reply with ONLY valid JSON: {{"is_valid": bool, "parsed_form": str, "reason": str, "variables": [str], "domain": str}}"""
    raw = await call_claude(prompt)
    result = extract_json(raw)
    passed = result.get("is_valid", False)
    return passed, result


# ---------------------------------------------------------------------------
# Level 1 — Triviality
# ---------------------------------------------------------------------------
async def level_1_triviality(text: str) -> tuple[bool, dict]:
    prompt = f"""Is this conjecture trivially true or false? Can it be proved/disproved in under 5 lines? Is it a known theorem?

Conjecture: {text}

Reply with ONLY valid JSON: {{"is_trivial": bool, "known_as": null, "proof_sketch": null, "reason": str}}
Set known_as to the theorem name if it's a known result, otherwise null."""
    raw = await call_claude(prompt)
    result = extract_json(raw)
    passed = not result.get("is_trivial", True)
    return passed, result


# ---------------------------------------------------------------------------
# Level 2 — Duplicate detection
# ---------------------------------------------------------------------------
async def level_2_duplicate(text: str) -> tuple[bool, dict]:
    prompt = f"""Is this conjecture equivalent to or a special case of any well-known conjecture or theorem? Search your knowledge thoroughly.

Conjecture: {text}

Reply with ONLY valid JSON: {{"is_duplicate": bool, "similar_to": null, "similarity": null, "reason": str}}"""
    raw = await call_claude(prompt)
    result = extract_json(raw)
    passed = not result.get("is_duplicate", True)
    return passed, result


# ---------------------------------------------------------------------------
# Level 3 — Computational counterexample
# ---------------------------------------------------------------------------
async def level_3_computational(text: str) -> tuple[bool, dict]:
    prompt = f"""Write a Python script that tries to find a counterexample to this conjecture. Try at least 3 approaches: brute force enumeration, random sampling, and edge cases.

Conjecture: {text}

The script MUST print ONLY a single JSON object as its last output line with this format:
{{"counterexample_found": bool, "counterexample": str_or_null, "n_tested": int, "reason": str}}

Write ONLY the Python code, no markdown fences, no explanation. The code must be self-contained and use only the standard library plus math/random/itertools/fractions/decimal."""
    raw = await call_claude(prompt)

    # Extract code
    code = raw.strip()
    if "```" in code:
        blocks = code.split("```")
        for block in blocks:
            block = block.strip()
            if block.startswith("python"):
                block = block[6:].strip()
            if "import" in block or "def " in block or "for " in block or "print" in block:
                code = block
                break

    result = {"counterexample_found": False, "counterexample": None, "code_used": code[:2000], "n_tested": 0, "reason": ""}
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False) as f:
            f.write(code)
            f.flush()
            tmp_path = f.name

        proc = await asyncio.to_thread(
            subprocess.run,
            [sys.executable, tmp_path],
            capture_output=True, text=True, timeout=30,
        )
        output = proc.stdout.strip()
        for line in reversed(output.split("\n")):
            line = line.strip()
            if line.startswith("{"):
                try:
                    parsed = json.loads(line)
                    result.update(parsed)
                    result["code_used"] = code[:2000]
                    break
                except json.JSONDecodeError:
                    continue
        if proc.returncode != 0 and not result.get("reason"):
            result["reason"] = f"Script error: {proc.stderr[:500]}"
    except subprocess.TimeoutExpired:
        result["reason"] = "Script timed out after 30s (no counterexample in time limit)"
    except Exception as e:
        result["reason"] = f"Execution error: {str(e)[:300]}"
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except Exception:
                pass

    passed = not result.get("counterexample_found", False)
    return passed, result


# ---------------------------------------------------------------------------
# Level 4 — Semantic attack
# ---------------------------------------------------------------------------
async def level_4_semantic(text: str) -> tuple[bool, dict]:
    prompt = f"""This conjecture survived parsing, triviality check, duplicate detection, and computational search for counterexamples. Try hard to break it.

Conjecture: {text}

Consider: (1) hidden assumptions that make it vacuously true, (2) degenerate cases, (3) asymptotic behavior, (4) connections to known hard problems, (5) why it might be unprovable.

Reply with ONLY valid JSON: {{"attack_successful": bool, "attack_type": null, "argument": null, "confidence": float_0_to_1, "reason": str}}"""
    raw = await call_claude(prompt)
    result = extract_json(raw)
    passed = not result.get("attack_successful", True)
    return passed, result


# ---------------------------------------------------------------------------
# Generate attack prompt for survivors
# ---------------------------------------------------------------------------
async def generate_attack_prompt(text: str, level_results: list) -> str:
    summary = json.dumps(level_results, indent=2)[:3000]
    prompt = f"""Generate a prompt that a user can paste into ChatGPT, Gemini, or Claude to further stress-test this conjecture.

Conjecture: {text}

This conjecture survived all 5 levels of automated refutation:
{summary}

Write a single, self-contained prompt (no preamble, no "here is a prompt" — just the prompt itself) that:
1. States the conjecture precisely
2. Summarizes what attacks already failed
3. Asks the AI to find deeper counterexamples, structural weaknesses, or connections to known impossibility results
4. Requests formal proof attempts"""
    return await call_claude(prompt)


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------
LEVELS = [
    (0, "parse", level_0_parse),
    (1, "triviality", level_1_triviality),
    (2, "duplicate", level_2_duplicate),
    (3, "computational", level_3_computational),
    (4, "semantic", level_4_semantic),
]


async def run_pipeline(conjecture_id: int, text: str) -> dict:
    await update_db(conjecture_id, status="processing")

    for level_num, level_name, level_fn in LEVELS:
        try:
            passed, result = await level_fn(text)
        except Exception as e:
            result = {"error": str(e)[:500], "reason": f"Infrastructure error: {str(e)[:200]}"}
            passed = True  # Don't refute on infrastructure errors

        await append_level_result(conjecture_id, level_num, result)

        if not passed:
            reason = result.get("reason") or result.get("argument") or json.dumps(result)[:300]
            await update_db(
                conjecture_id,
                status="refuted",
                refuted_at_level=level_num,
                refutation_reason=reason[:1000],
            )
            return {"status": "refuted", "level": level_num, "reason": reason}

    # Survived all levels — generate attack prompt
    try:
        def _get_results():
            with _db_connect() as conn:
                row = conn.execute(
                    "SELECT level_results FROM conjectures WHERE id = ?", (conjecture_id,)
                ).fetchone()
                return json.loads(row["level_results"] or "[]") if row else []

        level_results = await asyncio.to_thread(_get_results)
        attack = await generate_attack_prompt(text, level_results)
    except Exception:
        attack = f"Please try to refute this conjecture:\n\n{text}"

    await update_db(conjecture_id, status="survived", attack_prompt=attack)
    return {"status": "survived", "levels_passed": 5}

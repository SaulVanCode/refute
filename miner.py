#!/usr/bin/env python3
"""
REFUTE Auto-Miner — generates conjectures and submits them.

Uses your local 4090 (Ollama) to generate novel mathematical conjectures,
then submits them to the Refute server for refutation.

Usage:
    python miner.py              # mine 10 conjectures
    python miner.py 50           # mine 50
    python miner.py --forever    # mine until stopped
"""

import asyncio
import json
import sys
import httpx
import random

OLLAMA_URL = "http://localhost:11434"
OLLAMA_MODEL = "qwen2.5-coder:32b-instruct-q4_K_M"
REFUTE_URL = "http://localhost:8000"

# ── Conjecture generation prompts ─────────────────────────────────────
DOMAINS = [
    "number theory", "combinatorics", "graph theory", "analysis",
    "algebra", "topology", "probability", "geometry",
    "dynamical systems", "set theory", "logic", "measure theory",
    "group theory", "ring theory", "linear algebra", "category theory",
    "algebraic geometry", "differential equations", "statistics",
    "information theory", "fractal geometry", "ergodic theory",
]

STYLES = [
    "State a precise conjecture about prime numbers that is NOT a well-known conjecture.",
    "State a conjecture relating two seemingly unrelated mathematical objects.",
    "State a conjecture about a pattern you notice in a specific sequence.",
    "State a conjecture about an inequality involving standard functions.",
    "State a conjecture about the asymptotic behavior of a combinatorial quantity.",
    "State a conjecture about a geometric property of high-dimensional objects.",
    "State a conjecture involving modular arithmetic and a surprising divisibility.",
    "State a conjecture about the distribution of digits in mathematical constants.",
    "State a conjecture about eigenvalues of a specific family of matrices.",
    "State a conjecture about a recurrence relation and its closed form.",
    "State a conjecture about graph colorings or independence numbers.",
    "State a conjecture relating entropy and some algebraic structure.",
    "State a conjecture about continued fraction expansions.",
    "State a universal statement about all objects in some mathematical class.",
    "State a conjecture about scaling exponents in a physical or biological system.",
]


async def generate_conjecture():
    domain = random.choice(DOMAINS)
    style = random.choice(STYLES)

    prompt = f"""You are a creative mathematician specializing in {domain}.

{style}

Requirements:
- It must be PRECISE and FALSIFIABLE (clear variables, quantifiers, domain)
- It must NOT be a well-known conjecture (not Goldbach, Riemann, Collatz, etc.)
- It must be NOVEL — something a human mathematician might find interesting
- It should be testable computationally for small cases
- State ONLY the conjecture, nothing else. One paragraph max.
"""

    async with httpx.AsyncClient(timeout=120) as client:
        resp = await client.post(f"{OLLAMA_URL}/api/chat", json={
            "model": OLLAMA_MODEL,
            "stream": False,
            "messages": [
                {"role": "system", "content": "You generate novel mathematical conjectures. State only the conjecture, nothing else."},
                {"role": "user", "content": prompt},
            ],
        })
        resp.raise_for_status()
        return resp.json()["message"]["content"].strip()


async def submit(text):
    async with httpx.AsyncClient(timeout=300) as client:
        resp = await client.post(f"{REFUTE_URL}/submit", json={
            "text": text,
            "source": f"miner-{OLLAMA_MODEL.split(':')[0]}",
        })
        resp.raise_for_status()
        return resp.json()


async def mine(n):
    print(f"\n  REFUTE MINER")
    print(f"  Model: {OLLAMA_MODEL}")
    print(f"  Target: {'infinite' if n < 0 else n} conjectures")
    print(f"  Server: {REFUTE_URL}")
    print()

    i = 0
    survived = 0
    while n < 0 or i < n:
        i += 1
        print(f"  [{i}] Generating conjecture...", end="", flush=True)

        try:
            text = await generate_conjecture()
        except Exception as e:
            print(f" ERROR generating: {e}")
            await asyncio.sleep(2)
            continue

        # Truncate for display
        display = text[:80].replace("\n", " ")
        print(f"\n      {display}...")

        try:
            result = await submit(text)
        except Exception as e:
            print(f"      ERROR submitting: {e}")
            await asyncio.sleep(2)
            continue

        status = result.get("status", "?")
        level = result.get("level", "?")
        reason = (result.get("reason") or "")[:100]

        if status == "survived":
            survived += 1
            print(f"      >>> SURVIVED L{level}! <<<")
        else:
            print(f"      REFUTED L{level}: {reason}")

        print(f"      [{survived} survived / {i} total = {survived/i*100:.0f}%]")
        print()

    print(f"\n  DONE: {i} mined, {survived} survived ({survived/i*100:.1f}%)")


if __name__ == "__main__":
    if "--forever" in sys.argv:
        n = -1
    elif len(sys.argv) > 1 and sys.argv[1].isdigit():
        n = int(sys.argv[1])
    else:
        n = 10

    asyncio.run(mine(n))

#!/usr/bin/env python3
"""Seed the Refute database with famous conjectures from mathematics and science."""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

# Load .env
from pathlib import Path
env_file = Path(__file__).resolve().parent / ".env"
if env_file.exists():
    for line in env_file.read_text().splitlines():
        if "=" in line and not line.startswith("#"):
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip()
            if k and v:
                os.environ[k] = v

from pipeline import run_pipeline
from server import db_connect, run_migrations

CONJECTURES = [
    # ── Should be REFUTED (trivial / known theorems) ──────────────────
    {
        "text": "Every even integer greater than 2 is the sum of two prime numbers.",
        "author": "Christian Goldbach (1742)",
        "expect": "L2 duplicate — Goldbach's conjecture",
    },
    {
        "text": "There are infinitely many prime numbers.",
        "author": "Euclid (~300 BC)",
        "expect": "L1 trivial — Euclid's theorem, proved",
    },
    {
        "text": "The square root of 2 is irrational.",
        "author": "Hippasus (~500 BC)",
        "expect": "L1 trivial — proved by contradiction",
    },
    {
        "text": "1 + 1 = 3",
        "author": "test_garbage",
        "expect": "L0 or L1 — trivially false",
    },

    # ── Should be REFUTED at L2 (known conjectures) ───────────────────
    {
        "text": "Every map on a plane can be colored with at most four colors such that no two adjacent regions share the same color.",
        "author": "Francis Guthrie (1852)",
        "expect": "L1 trivial — Four Color Theorem, proved 1976",
    },
    {
        "text": "For every integer n > 1, if you repeatedly apply the function f(n) = n/2 if n is even, f(n) = 3n+1 if n is odd, you will eventually reach 1.",
        "author": "Lothar Collatz (1937)",
        "expect": "L2 duplicate — Collatz conjecture",
    },

    # ── Should SURVIVE (genuinely open or novel) ──────────────────────
    {
        "text": "There are infinitely many pairs of primes (p, p+2) where both p and p+2 are prime.",
        "author": "Twin Prime Conjecture",
        "expect": "L2 duplicate — but technically still open, may pass",
    },
    {
        "text": "All non-trivial zeros of the Riemann zeta function have real part equal to 1/2.",
        "author": "Bernhard Riemann (1859)",
        "expect": "L2 duplicate — Riemann Hypothesis",
    },

    # ── ProtoScience conjectures ──────────────────────────────────────
    {
        "text": (
            "Let A = {alpha_1, ..., alpha_n} be the set of exponents from n >= 20 independently "
            "discovered power laws Y = C * X^alpha across distinct scientific domains. Let F = "
            "{p/q : p,q in Z, 1 <= q <= 4, 0 <= p/q <= 5} be the set of simple fractions. "
            "Define d(A) = (1/n) * sum(min_{f in F} |alpha_i - f|) and d_U = E[min_{f in F} |U - f|] "
            "where U ~ Uniform(0, 5). Then d(A) / d_U < 0.5."
        ),
        "author": "Saul (ProtoScience E117)",
        "expect": "Should survive — novel, empirically supported, formally stated",
    },
    {
        "text": (
            "Let R = {r_1, ..., r_m} be the set of ratios r_i = s_{i+1}/s_i between consecutive "
            "characteristic scales within m >= 10 distinct physical systems (spectral peaks, spatial "
            "hierarchies, allometric levels). Let C = {phi, sqrt(2), 4/3, 3/2, 2, e, pi}. "
            "For any c in C, the mean distance (1/m)*sum|r_i - c| is NOT significantly less than "
            "E[|V - c|] where V ~ LogUniform(1, 5) at the p < 0.05 level. That is, no single "
            "mathematical constant is a universal attractor for scale ratios."
        ),
        "author": "Saul (ProtoScience E117)",
        "expect": "Should survive — novel negative result, formally stated",
    },
    {
        "text": (
            "Let G be the class of recursive-geometric systems (systems whose structure is generated "
            "by iterated subdivision or branching under conservation constraints). Let R_G be the set "
            "of ratios between consecutive structural scales in systems from G. Then the fraction of "
            "elements of R_G for which 4/3 is the nearest element of {phi, sqrt(2), 4/3, sqrt(3), "
            "3/2, 2, e, 3, pi, 4} exceeds 0.5."
        ),
        "author": "Saul (ProtoScience E117)",
        "expect": "Should survive or semantic attack — strong but specific",
    },

    # ── Novel math conjectures (non-trivial, testable) ────────────────
    {
        "text": (
            "For any prime p > 3, the number p^2 - 1 is always divisible by 24."
        ),
        "author": "Classical",
        "expect": "L1 — trivially provable (p^2 - 1 = (p-1)(p+1), consecutive evens * multiple of 3)",
    },
    {
        "text": (
            "There exist infinitely many primes p such that 2p + 1 is also prime (Sophie Germain primes)."
        ),
        "author": "Sophie Germain (~1800)",
        "expect": "L2 — known open conjecture",
    },
    {
        "text": (
            "Every odd integer greater than 5 can be written as the sum of three primes."
        ),
        "author": "Goldbach (weak version)",
        "expect": "L1 — proved by Helfgott (2013)",
    },
    {
        "text": (
            "The decimal expansion of pi contains every finite sequence of digits."
        ),
        "author": "Normality of pi (unproven)",
        "expect": "L2 — related to normality conjecture, still open",
    },
]


async def seed():
    run_migrations()
    print(f"Seeding {len(CONJECTURES)} conjectures...\n")

    for i, c in enumerate(CONJECTURES):
        text = c["text"]
        author = c["author"]
        expect = c["expect"]

        # Insert into DB
        with db_connect() as conn:
            cur = conn.execute(
                "INSERT INTO conjectures (text, author, submitted_at, created_at) VALUES (?, ?, datetime('now'), datetime('now'))",
                (text, author),
            )
            cid = cur.lastrowid

        print(f"  [{i+1}/{len(CONJECTURES)}] #{cid}: {text[:80]}...")
        print(f"    Expected: {expect}")

        # Run pipeline
        result = await run_pipeline(cid, text)
        status = result.get("status", "unknown")
        level = result.get("level", "all")

        if status == "refuted":
            print(f"    Result:   REFUTED at L{level}")
            reason = result.get("reason", "")[:100]
            print(f"    Reason:   {reason}")
        else:
            print(f"    Result:   SURVIVED all levels")
        print()

    # Summary
    with db_connect() as conn:
        total = conn.execute("SELECT COUNT(*) FROM conjectures").fetchone()[0]
        survived = conn.execute("SELECT COUNT(*) FROM conjectures WHERE status = 'survived'").fetchone()[0]
        refuted = conn.execute("SELECT COUNT(*) FROM conjectures WHERE status = 'refuted'").fetchone()[0]

    print("=" * 60)
    print(f"  SEED COMPLETE: {total} conjectures")
    print(f"  Survived: {survived}")
    print(f"  Refuted:  {refuted}")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(seed())

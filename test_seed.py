#!/usr/bin/env python3
"""Quick test: run 3 conjectures through the pipeline."""

import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

# Load .env from project root BEFORE importing pipeline
from pathlib import Path
for env_file in [Path(__file__).resolve().parent / ".env", Path.home() / "refute" / ".env"]:
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip()
                if k and v:
                    os.environ[k] = v
        break

# Now import after env is set
from pipeline import run_pipeline  # noqa: E402
from server import db_connect, run_migrations  # noqa: E402

TESTS = [
    ("1 + 1 = 3", "test_garbage", "Should be refuted at L0 or L1"),
    ("There are infinitely many prime numbers.", "Euclid", "Should be refuted at L1 (known theorem)"),
    (
        "For the set S of all empirically discovered power laws Y = C * X^alpha, "
        "the mean distance from |alpha| to the nearest simple fraction p/q (q <= 4) "
        "is significantly less than expected under a uniform distribution. "
        "Empirically, d(alpha) <= 0.5 * d_random.",
        "Saul (ProtoScience E117)",
        "Should SURVIVE — novel, empirically supported"
    ),
]


async def main():
    run_migrations()

    # Clean slate
    with db_connect() as conn:
        conn.execute("DELETE FROM conjectures")

    for text, author, expect in TESTS:
        with db_connect() as conn:
            cur = conn.execute(
                "INSERT INTO conjectures (text, author, submitted_at, created_at) "
                "VALUES (?, ?, datetime('now'), datetime('now'))",
                (text, author),
            )
            cid = cur.lastrowid

        print(f"\n{'='*60}")
        print(f"  #{cid}: {text[:70]}...")
        print(f"  Expected: {expect}")
        print(f"{'='*60}")

        result = await run_pipeline(cid, text)
        status = result.get("status")
        level = result.get("level", "all")

        if status == "refuted":
            print(f"\n  >> REFUTED at L{level}")
            print(f"     {result.get('reason', '')[:200]}")
        else:
            print(f"\n  >> SURVIVED all levels!")

    # Show DB state
    print(f"\n{'='*60}")
    print("  FINAL DB STATE")
    print(f"{'='*60}")
    with db_connect() as conn:
        rows = conn.execute("SELECT id, status, level_reached, refuted_at_level, text FROM conjectures").fetchall()
        for r in rows:
            print(f"  #{r['id']} [{r['status']:>10s}] L{r['level_reached']} | {r['text'][:60]}...")


if __name__ == "__main__":
    asyncio.run(main())

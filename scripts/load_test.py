"""Load test the API: many visitors at once, and the daily cap under concurrency.

    make demo   # API on :8000 replaying the recorded answers, in another shell
    python scripts/load_test.py http://localhost:8000 [--concurrency 20] \
        [--database-url postgresql://secqa:secqa@localhost:5440/secqa]

Run it against the replay demo, so model replies come from the cache: this measures the app's
own work (understanding, embedding, search, validation, the database) and its behaviour under
concurrency, not the model's speed or cost. The API must trust the test as a proxy
(TRUSTED_PROXIES includes 127.0.0.1, the default) so each simulated visitor gets its own IP from
X-Forwarded-For.

Scenarios:
1. Refusals decided in code (no search, no model), many at once.
2. New questions (understanding, embedding, search, a replayed model reply, validation, storing
   the answer), each from a different visitor.
3. The same questions again: stored answers.
4. One visitor firing 30 new questions at once: exactly 20 may get through (the visitor cap).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]


def tune_questions() -> list[str]:
    sys.path.insert(0, str(ROOT))
    from eval.questions import load_questions

    return [q.question for q in load_questions() if q.split == "tune" and q.type != "refuse"]


REFUSALS = [
    "Should I buy Ford stock?",
    "What will Apple's revenue be in 2030?",
    "Tell me about Tesla's risks",
    "What's a good recipe for banana bread?",
    "What was Walmart's revenue in fiscal 2019?",
]


async def ask(client: httpx.AsyncClient, question: str, ip: str) -> tuple[int, float, str]:
    started = time.monotonic()
    r = await client.post(
        "/api/ask", json={"question": question}, headers={"x-forwarded-for": ip}, timeout=180
    )
    elapsed = time.monotonic() - started
    final = ""
    if r.status_code == 200:
        events = [b for b in r.text.split("\n\n") if b.startswith("event: ")]
        last = events[-1].split("\n")[0].removeprefix("event: ") if events else "none"
        final = last
    return r.status_code, elapsed, final


def ip() -> str:
    n = uuid.uuid4().int
    return f"10.{n % 250}.{(n >> 8) % 250}.{(n >> 16) % 250}"


async def scenario(name, client, jobs, concurrency) -> dict:
    sem = asyncio.Semaphore(concurrency)

    async def run(q, addr):
        async with sem:
            return await ask(client, q, addr)

    started = time.monotonic()
    results = await asyncio.gather(*(run(q, a) for q, a in jobs), return_exceptions=True)
    wall = time.monotonic() - started
    errors = [r for r in results if isinstance(r, Exception)]
    ok = [r for r in results if not isinstance(r, Exception)]
    latencies = sorted(r[1] for r in ok)
    codes: dict[str, int] = {}
    for code, _, last in ok:
        key = f"{code} {last}".strip()
        codes[key] = codes.get(key, 0) + 1
    p95 = latencies[min(len(latencies) - 1, int(0.95 * len(latencies)))] if latencies else 0
    out = {
        "scenario": name,
        "requests": len(jobs),
        "concurrency": concurrency,
        "wall_s": round(wall, 2),
        "per_s": round(len(jobs) / wall, 2) if wall else 0,
        "p50_s": round(statistics.median(latencies), 2) if latencies else 0,
        "p95_s": round(p95, 2),
        "outcomes": codes,
        "exceptions": [repr(e)[:120] for e in errors[:3]],
    }
    print(json.dumps(out))
    return out


async def main(base: str, concurrency: int, database_url: str | None) -> int:
    questions = tune_questions()
    if database_url:  # forget stored answers, so scenario 2 really runs the whole pipeline
        import psycopg

        with psycopg.connect(database_url, autocommit=True) as conn:
            conn.execute("DELETE FROM answers WHERE question = ANY(%s)", (questions,))
    async with httpx.AsyncClient(base_url=base) as client:
        await scenario("refusals", client, [(q, ip()) for q in REFUSALS * 10], concurrency)
        fresh = [(q, ip()) for q in questions]
        results = [await scenario("new questions", client, fresh, concurrency)]
        results.append(await scenario("stored answers", client, fresh, concurrency))
        one = ip()
        # 30 different new questions from one visitor. In replay mode their model replies are not
        # recorded, so the accepted ones end in an error event; only 200 vs 429 matters here.
        burst = [(f"What does Walmart say about supply topic {i}?", one) for i in range(30)]
        capped = await scenario("one visitor, 30 at once", client, burst, 30)
        accepted = sum(v for k, v in capped["outcomes"].items() if k.startswith("200"))
        limited = capped["outcomes"].get("429", 0)
        print(f"cap check: {accepted} accepted, {limited} refused with 429 (cap is 20)")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base")
    parser.add_argument("--concurrency", type=int, default=20)
    parser.add_argument(
        "--database-url", help="local demo database: clear stored eval answers first"
    )
    args = parser.parse_args()
    sys.exit(asyncio.run(main(args.base.rstrip("/"), args.concurrency, args.database_url)))

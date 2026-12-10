"""Probe an authorized Night Watch URL and replay the official Night 0 fixture."""

import argparse
import asyncio
import json
import math
from pathlib import Path
from statistics import median
from time import perf_counter
from uuid import uuid4

import httpx


FIXTURE = Path(__file__).resolve().parents[1] / "Night_Watch_Night_0.json"
REQUEST_SECONDS = 8
WAVE_STAGGER_SECONDS = 0.075


def delivery_groups(fixture):
    blocks = set()
    by_seq = {row["event"]["seq"]: row for row in fixture["deliveries"]}
    for row in fixture["deliveries"]:
        if row["wave"] == "seq":
            yield [row]
        elif row["block"] not in blocks:
            block = row["block"]
            blocks.add(block)
            wave = fixture["waves"][block]
            if wave["kind"] != "ooo":
                raise ValueError("Unexpected delivery wave in the Night 0 fixture")
            yield [by_seq[seq] for seq in wave["order"]]


def matches(actual, expected):
    if not isinstance(actual, dict):
        return False
    remaining = actual.copy()
    if "explanation" in expected:
        explanation = remaining.pop("explanation", None)
        if not isinstance(explanation, str) or not explanation.strip():
            return False
    graded = {key: value for key, value in expected.items() if key != "explanation"}
    # JSON encoding distinguishes booleans from integers and integers from decimals.
    return json.dumps(remaining, sort_keys=True) == json.dumps(graded, sort_keys=True)


async def probe(client, method, path, expected_status, expected_body, label, payload=None):
    began = perf_counter()
    try:
        async with asyncio.timeout(REQUEST_SECONDS):
            response = await client.request(method, path, json=payload)
    except (TimeoutError, httpx.RequestError) as error:
        elapsed = (perf_counter() - began) * 1000
        print(f"{label}: {type(error).__name__}, {elapsed:.2f} ms")
        return False, elapsed

    elapsed = (perf_counter() - began) * 1000
    try:
        correct = response.status_code == expected_status and matches(response.json(), expected_body)
    except ValueError:
        correct = False
    within_budget = elapsed < REQUEST_SECONDS * 1000
    print(f"{label}: HTTP {response.status_code}, {elapsed:.2f} ms, "
          f"{'PASS' if correct and within_budget else 'MISMATCH OR DEADLINE MISS'}")
    return correct and within_budget, elapsed


def print_latency(label, samples):
    ordered = sorted(samples)
    p95 = ordered[math.ceil(0.95 * len(ordered)) - 1]
    print(f"{label} latency (ms, n={len(ordered)}): "
          f"min {ordered[0]:.2f}, median {median(ordered):.2f}, p95 {p95:.2f}, max {ordered[-1]:.2f}")


async def replay(base_url, fixture):
    session_id = f"S-NIGHT0-SMOKE-{uuid4().hex}"
    async with httpx.AsyncClient(base_url=base_url, follow_redirects=False, trust_env=False) as client:
        health = []
        for _ in range(5):
            result = await probe(client, "GET", "/health", 200, {"status": "ok"}, "GET /health")
            health.append(result[1])
            if not result[0]:
                print_latency("GET /health", health)
                return 1
        print_latency("GET /health", health)

        async def submit(row):
            payload = {**row["event"], "session_id": session_id}
            return await probe(client, "POST", "/decide", row["status"], row["body"],
                               f"POST /decide seq {payload['seq']}", payload)

        results = []
        for group in delivery_groups(fixture):
            if len(group) == 1:
                results.append(await submit(group[0]))
                if len(results) == 1 and not results[0][0]:
                    break
                continue
            tasks = []
            for row in group:
                if tasks:
                    await asyncio.sleep(WAVE_STAGGER_SECONDS)
                tasks.append(asyncio.create_task(submit(row)))
            results.extend(await asyncio.gather(*tasks))

    print_latency("POST /decide", [elapsed for _, elapsed in results])
    passed = sum(ok for ok, _ in results)
    expected = len(fixture["deliveries"])
    print(f"Night 0: {passed}/{expected} passed, {len(results) - passed} mismatches, "
          f"{expected - len(results)} not attempted")
    return 0 if passed == expected else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base_url", help="Authorized HTTPS service origin")
    parser.add_argument("--allow-loopback", action="store_true", help="Allow HTTP on a loopback address")
    args = parser.parse_args()
    try:
        base_url = httpx.URL(args.base_url)
    except httpx.InvalidURL:
        parser.error("Provide a valid HTTPS origin.")
    local = args.allow_loopback and base_url.host in {"localhost", "127.0.0.1", "::1"}
    if (not base_url.host or not (base_url.scheme == "https" or (local and base_url.scheme == "http"))
            or base_url.userinfo or base_url.query or base_url.fragment or base_url.path not in {"", "/"}):
        parser.error("Use an HTTPS origin without credentials, a path, or query parameters.")

    fixture = json.loads(FIXTURE.read_text(encoding="utf-8-sig"))
    return asyncio.run(replay(base_url, fixture))


if __name__ == "__main__":
    raise SystemExit(main())

"""Replay all official Night 0 checks with the production application."""

from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

import pytest
import httpx
from fastapi.testclient import TestClient

from app.main import create_app
from tests import send
from tests.test_concurrency import wait_for_pending

FIXTURE = Path(__file__).resolve().parents[1] / "Night_Watch_Night_0.json"


@pytest.mark.skipif(not FIXTURE.is_file(), reason="Official Night 0 fixture is unavailable")
def test_night_0_production_replay(monkeypatch):
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8-sig"))
    deliveries = {row["event"]["seq"]: row for row in fixture["deliveries"]}
    wave = fixture["waves"][0]["order"]
    async def unexpected_provider_call(*args, **kwargs):
        raise AssertionError("Production Night 0 should compile locally without a provider request")

    monkeypatch.setattr(httpx.AsyncClient, "post", unexpected_provider_call)
    with TestClient(create_app()) as client:
        for seq in (1, 2):
            row = deliveries[seq]
            reply = send(client, row["event"])
            assert (reply.status_code, reply.json()) == (row["status"], row["body"])

        state = client.app.state.processor.sessions["S-014"]
        first, second = (deliveries[seq] for seq in wave)
        with ThreadPoolExecutor(max_workers=2) as executor:
            outstanding = executor.submit(send, client, first["event"])
            client.portal.call(wait_for_pending, state, wave[0])
            assert not outstanding.done()
            reply = send(client, second["event"])
            assert (reply.status_code, reply.json()) == (second["status"], second["body"])
            reply = outstanding.result(timeout=3)
            assert (reply.status_code, reply.json()) == (first["status"], first["body"])

        for seq in (5, 6, 7):
            row = deliveries[seq]
            reply = send(client, row["event"])
            assert reply.status_code == row["status"]
            if seq != 6:
                assert reply.json() == row["body"]
            else:
                body = reply.json()
                for field in ("decision", "reason_codes", "matched_rules", "actions", "balance_after", "facts"):
                    assert body[field] == row["body"][field]
                assert body["explanation"]
        assert tuple(state.history) == tuple(range(1, 8))
        assert state.balances == {"A-113": 65000}
        assert state.accounts["A-113"].posted_balance == 80000
        assert state.accounts["A-113"].reserved_balance == 15000
        assert state.ledger.holds[6].status == "OPEN"
        state.ledger.verify()

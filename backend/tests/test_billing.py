"""Automated tests for Stage 6 server-side per-minute call billing."""

import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from app import create_app

SEED_PHONE = "+910000000001"
SEED_LISTENER_ID = "listener_asha"


class FakeClock:
    """Deterministic UTC clock for testing minute-boundary billing without sleeping."""

    def __init__(self, initial=None):
        self.current = initial or datetime(2026, 12, 6, 18, 0, 0, tzinfo=timezone.utc)

    def now(self):
        return self.current

    def advance(self, seconds):
        self.current = self.current + timedelta(seconds=seconds)


@pytest.fixture()
def temp_db_path(tmp_path):
    """Provide an isolated temporary SQLite database file per test."""
    return tmp_path / "test_billing_pulse.db"


@pytest.fixture()
def clock(monkeypatch):
    """Install a controllable clock for wallet top-up and call billing routes."""
    fake_clock = FakeClock()
    monkeypatch.setattr("app.wallet.routes.utc_now", fake_clock.now)
    monkeypatch.setattr("app.calls.routes.utc_now", fake_clock.now)
    return fake_clock


@pytest.fixture()
def app(temp_db_path):
    """Create a Flask test app backed by a temporary SQLite database."""
    return create_app(
        config_overrides={
            "TESTING": True,
            "APP_ENV": "development",
            "IS_PRODUCTION": False,
            "EXPOSE_DEV_OTP": True,
            "DATABASE_PATH": str(temp_db_path),
        }
    )


@pytest.fixture()
def client(app):
    """Return a Flask test client."""
    return app.test_client()


def _login_and_topup(client, amount_rupees=0):
    """Authenticate seeded caller and optionally top up wallet."""
    otp_code = client.post("/auth/otp/request", json={"phone": SEED_PHONE}).get_json()["dev_otp"]
    token = client.post(
        "/auth/otp/verify",
        json={"phone": SEED_PHONE, "code": otp_code},
    ).get_json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    if amount_rupees > 0:
        resp = client.post("/wallet/topups", json={"amount": amount_rupees}, headers=headers)
        assert resp.status_code == 201

    return headers


def test_starting_call_with_five_rupees_charges_one_rupee(client, clock, temp_db_path):
    """Starting a call with ₹5 deducts ₹1 (100 paise) upfront for minute 1."""
    headers = _login_and_topup(client, amount_rupees=5)

    resp = client.post("/calls", json={"listener_id": SEED_LISTENER_ID}, headers=headers)
    assert resp.status_code == 201
    data = resp.get_json()

    assert data["status"] == "active"
    assert data["billed_minutes"] == 1
    assert data["total_charged_paise"] == 100
    assert data["balance_paise"] == 400
    assert data["balance_rupees"] == 4.0

    txs = client.get("/wallet/transactions", headers=headers).get_json()["transactions"]
    assert txs[0]["transaction_type"] == "debit"
    assert txs[0]["amount_paise"] == 100
    assert txs[0]["description"] == "Pulse call minute 1"

    conn = sqlite3.connect(temp_db_path)
    try:
        charges = conn.execute(
            "SELECT billable_minute, amount_paise FROM call_charges WHERE call_id = ?;",
            (data["call_id"],),
        ).fetchall()
    finally:
        conn.close()
    assert charges == [(1, 100)]


def test_starting_call_with_zero_balance_is_rejected_without_active_call(client, clock, temp_db_path):
    """Zero-balance caller receives 402 and no active call or debit is created."""
    headers = _login_and_topup(client, amount_rupees=0)

    resp = client.post("/calls", json={"listener_id": SEED_LISTENER_ID}, headers=headers)
    assert resp.status_code == 402
    assert "insufficient" in resp.get_json()["message"].lower()

    conn = sqlite3.connect(temp_db_path)
    try:
        call_count = conn.execute("SELECT COUNT(*) FROM calls;").fetchone()[0]
        charge_count = conn.execute("SELECT COUNT(*) FROM call_charges;").fetchone()[0]
    finally:
        conn.close()

    assert call_count == 0
    assert charge_count == 0
    assert client.get("/wallet", headers=headers).get_json()["balance_paise"] == 0


def test_two_heartbeats_within_same_minute_do_not_duplicate_charges(client, clock):
    """Multiple heartbeats inside minute 1 (e.g., at 15s and 59s) do not add extra charges."""
    headers = _login_and_topup(client, amount_rupees=5)
    call_id = client.post(
        "/calls", json={"listener_id": SEED_LISTENER_ID}, headers=headers
    ).get_json()["call_id"]

    clock.advance(15)
    hb1 = client.post(f"/calls/{call_id}/heartbeat", headers=headers)
    assert hb1.status_code == 200
    assert hb1.get_json()["elapsed_seconds"] == 15
    assert hb1.get_json()["billed_minutes"] == 1
    assert hb1.get_json()["balance_paise"] == 400
    assert hb1.get_json()["billing"]["newly_billed_minutes"] == []

    clock.advance(44)  # 59s total
    hb2 = client.post(f"/calls/{call_id}/heartbeat", headers=headers)
    assert hb2.status_code == 200
    assert hb2.get_json()["elapsed_seconds"] == 59
    assert hb2.get_json()["billed_minutes"] == 1
    assert hb2.get_json()["balance_paise"] == 400
    assert hb2.get_json()["billing"]["newly_billed_minutes"] == []


def test_call_at_61_seconds_charges_two_rupees_total(client, clock, temp_db_path):
    """At 61 seconds, minute 1 and minute 2 are both charged (₹2 = 200 paise total)."""
    headers = _login_and_topup(client, amount_rupees=5)
    call_id = client.post(
        "/calls", json={"listener_id": SEED_LISTENER_ID}, headers=headers
    ).get_json()["call_id"]

    clock.advance(61)
    hb = client.post(f"/calls/{call_id}/heartbeat", headers=headers)
    assert hb.status_code == 200
    body = hb.get_json()

    assert body["status"] == "active"
    assert body["auto_ended"] is False
    assert body["elapsed_seconds"] == 61
    assert body["billed_minutes"] == 2
    assert body["total_charged_paise"] == 200
    assert body["balance_paise"] == 300
    assert body["billing"]["newly_billed_minutes"] == [2]

    txs = client.get("/wallet/transactions", headers=headers).get_json()["transactions"]
    debits = [tx for tx in txs if tx["transaction_type"] == "debit"]
    assert [(tx["description"], tx["amount_paise"]) for tx in debits] == [
        ("Pulse call minute 2", 100),
        ("Pulse call minute 1", 100),
    ]


def test_one_rupee_call_auto_ends_at_60_second_boundary_without_extra_debit(
    client, clock, temp_db_path
):
    """Starting with ₹1 pays minute 1; at >=60s the call auto-ends at +60s with ₹0 balance."""
    headers = _login_and_topup(client, amount_rupees=1)
    start_resp = client.post(
        "/calls", json={"listener_id": SEED_LISTENER_ID}, headers=headers
    )
    assert start_resp.status_code == 201
    start_data = start_resp.get_json()
    call_id = start_data["call_id"]
    assert start_data["balance_paise"] == 0

    expected_end_iso = (clock.now() + timedelta(seconds=60)).isoformat()

    clock.advance(65)
    hb = client.post(f"/calls/{call_id}/heartbeat", headers=headers)
    assert hb.status_code == 200
    hb_data = hb.get_json()

    assert hb_data["status"] == "ended"
    assert hb_data["auto_ended"] is True
    assert hb_data["end_reason"] == "insufficient_balance"
    assert hb_data["ended_at"] == expected_end_iso
    assert hb_data["elapsed_seconds"] == 60
    assert hb_data["billed_minutes"] == 1
    assert hb_data["total_charged_paise"] == 100
    assert hb_data["balance_paise"] == 0
    assert hb_data["billing"]["newly_billed_minutes"] == []

    # Wallet must stay at 0 (never negative) and have only 1 debit transaction.
    assert client.get("/wallet", headers=headers).get_json()["balance_paise"] == 0
    txs = client.get("/wallet/transactions", headers=headers).get_json()["transactions"]
    debits = [tx for tx in txs if tx["transaction_type"] == "debit"]
    assert len(debits) == 1

    # Subsequent heartbeat after auto-end is rejected as ended.
    assert client.post(f"/calls/{call_id}/heartbeat", headers=headers).status_code == 409


def test_late_heartbeat_processes_multiple_elapsed_minutes_and_auto_ends_when_exhausted(
    client, clock
):
    """Late heartbeat charges unpaid minutes in order and stops at first unaffordable minute."""
    # Case A: ₹5 covers 4 minutes (up to 185s), leaving ₹1.
    headers_rich = _login_and_topup(client, amount_rupees=5)
    call_a = client.post(
        "/calls", json={"listener_id": SEED_LISTENER_ID}, headers=headers_rich
    ).get_json()["call_id"]

    clock.advance(185)  # floor(185/60)+1 = minute 4
    hb_a = client.post(f"/calls/{call_a}/heartbeat", headers=headers_rich)
    assert hb_a.status_code == 200
    data_a = hb_a.get_json()
    assert data_a["status"] == "active"
    assert data_a["billed_minutes"] == 4
    assert data_a["total_charged_paise"] == 400
    assert data_a["balance_paise"] == 100
    assert data_a["billing"]["newly_billed_minutes"] == [2, 3, 4]
    assert client.post(f"/calls/{call_a}/end", headers=headers_rich).status_code == 200

    # Case B: Remaining ₹1 lets caller start new call (0 left), or top up ₹1 more (total ₹2).
    # Top up ₹1 -> total ₹2; minute 1 takes ₹1, jump 185s -> minute 2 takes last ₹1, minute 3 auto-ends at +120s.
    assert client.post("/wallet/topups", json={"amount": 1}, headers=headers_rich).status_code == 201
    call_b_start = client.post(
        "/calls", json={"listener_id": SEED_LISTENER_ID}, headers=headers_rich
    ).get_json()
    call_b = call_b_start["call_id"]
    assert call_b_start["balance_paise"] == 100

    expected_end_b = (clock.now() + timedelta(seconds=120)).isoformat()
    clock.advance(185)
    hb_b = client.post(f"/calls/{call_b}/heartbeat", headers=headers_rich)
    assert hb_b.status_code == 200
    data_b = hb_b.get_json()
    assert data_b["status"] == "ended"
    assert data_b["auto_ended"] is True
    assert data_b["ended_at"] == expected_end_b
    assert data_b["elapsed_seconds"] == 120
    assert data_b["billed_minutes"] == 2
    assert data_b["balance_paise"] == 0
    assert data_b["billing"]["newly_billed_minutes"] == [2]


def test_repeated_heartbeats_at_same_boundary_never_duplicate_charges(client, clock, temp_db_path):
    """Repeated heartbeats after crossing 60s charge minute 2 only once, enforced by DB constraint."""
    headers = _login_and_topup(client, amount_rupees=5)
    call_id = client.post(
        "/calls", json={"listener_id": SEED_LISTENER_ID}, headers=headers
    ).get_json()["call_id"]

    clock.advance(61)
    hb1 = client.post(f"/calls/{call_id}/heartbeat", headers=headers).get_json()
    hb2 = client.post(f"/calls/{call_id}/heartbeat", headers=headers).get_json()
    hb3 = client.post(f"/calls/{call_id}/heartbeat", headers=headers).get_json()

    assert hb1["billed_minutes"] == 2
    assert hb2["billed_minutes"] == 2
    assert hb3["billed_minutes"] == 2
    assert hb2["billing"]["newly_billed_minutes"] == []
    assert hb3["billing"]["newly_billed_minutes"] == []
    assert hb3["balance_paise"] == 300

    # Confirm database unique constraint prevents duplicate (call_id, billable_minute) inserts.
    conn = sqlite3.connect(temp_db_path)
    try:
        wallet_id, tx_id = conn.execute(
            "SELECT wallet_id, wallet_transaction_id FROM call_charges WHERE call_id = ? LIMIT 1;",
            (call_id,),
        ).fetchone()
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO call_charges (
                    call_id, wallet_id, wallet_transaction_id, billable_minute, amount_paise, billed_at
                )
                VALUES (?, ?, ?, 2, 100, ?);
                """,
                (call_id, wallet_id, tx_id, clock.now().isoformat()),
            )
    finally:
        conn.close()


def test_manual_call_end_adds_no_extra_charge_and_remains_idempotent(client, clock):
    """Ending a call manually adds zero extra charges and keeps original ended_at."""
    headers = _login_and_topup(client, amount_rupees=5)
    call_id = client.post(
        "/calls", json={"listener_id": SEED_LISTENER_ID}, headers=headers
    ).get_json()["call_id"]

    clock.advance(75)
    hb = client.post(f"/calls/{call_id}/heartbeat", headers=headers).get_json()
    assert hb["billed_minutes"] == 2
    assert hb["balance_paise"] == 300

    clock.advance(10)  # 85s total
    end1 = client.post(f"/calls/{call_id}/end", headers=headers)
    assert end1.status_code == 200
    end1_data = end1.get_json()
    assert end1_data["status"] == "ended"
    assert end1_data["already_ended"] is False
    assert end1_data["billed_minutes"] == 2
    assert end1_data["total_charged_paise"] == 200
    assert end1_data["balance_paise"] == 300

    clock.advance(30)
    end2 = client.post(f"/calls/{call_id}/end", headers=headers)
    assert end2.status_code == 200
    end2_data = end2.get_json()
    assert end2_data["already_ended"] is True
    assert end2_data["ended_at"] == end1_data["ended_at"]
    assert end2_data["billed_minutes"] == 2
    assert end2_data["balance_paise"] == 300

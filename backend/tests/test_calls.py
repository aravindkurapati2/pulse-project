"""Automated tests for Stage 5 call lifecycle (start, heartbeat, end)."""

import sqlite3
from datetime import timedelta

import pytest

from app import create_app
from app.auth.security import utc_now
from app.database import init_db

SEED_PHONE = "+910000000001"
SECOND_PHONE = "+910000000002"
SEED_LISTENER_ID = "listener_asha"


@pytest.fixture()
def temp_db_path(tmp_path):
    """Provide an isolated temporary SQLite database file per test."""
    return tmp_path / "test_calls_pulse.db"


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


def _login_and_get_headers(client, phone=SEED_PHONE, topup_rupees=0):
    """Authenticate via Stage 3 OTP endpoints, optionally top up, and return headers."""
    otp_resp = client.post("/auth/otp/request", json={"phone": phone})
    assert otp_resp.status_code == 200
    otp_code = otp_resp.get_json()["dev_otp"]

    verify_resp = client.post(
        "/auth/otp/verify",
        json={"phone": phone, "code": otp_code},
    )
    assert verify_resp.status_code == 200
    token = verify_resp.get_json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    if topup_rupees > 0:
        topup_resp = client.post(
            "/wallet/topups",
            json={"amount": topup_rupees},
            headers=headers,
        )
        assert topup_resp.status_code == 201

    return headers


def test_seeded_listener_asha_exists_without_duplicates_on_reinit(app, temp_db_path):
    """Re-initializing DB keeps exactly one seeded listener Asha."""
    with app.app_context():
        init_db()
        init_db()

    conn = sqlite3.connect(temp_db_path)
    try:
        rows = conn.execute(
            "SELECT id, name, is_active FROM listeners WHERE id = ?;",
            (SEED_LISTENER_ID,),
        ).fetchall()
    finally:
        conn.close()

    assert rows == [(SEED_LISTENER_ID, "Asha", 1)]


def test_authenticated_caller_can_start_call_with_asha(client, temp_db_path):
    """Authenticated caller with balance can start an active call with Asha."""
    headers = _login_and_get_headers(client, SEED_PHONE, topup_rupees=5)

    resp = client.post("/calls", json={"listener_id": SEED_LISTENER_ID}, headers=headers)
    assert resp.status_code == 201
    body = resp.get_json()

    assert body["call_id"].startswith("call_")
    assert body["status"] == "active"
    assert body["listener"] == {"id": SEED_LISTENER_ID, "name": "Asha"}
    assert body["started_at"]
    assert body["last_heartbeat_at"] == body["started_at"]
    assert body["billed_minutes"] == 1
    assert body["balance_paise"] == 400

    conn = sqlite3.connect(temp_db_path)
    try:
        row = conn.execute(
            "SELECT id, listener_id, status, ended_at FROM calls WHERE id = ?;",
            (body["call_id"],),
        ).fetchone()
    finally:
        conn.close()

    assert row == (body["call_id"], SEED_LISTENER_ID, "active", None)


def test_unauthenticated_caller_cannot_access_call_endpoints(client):
    """Unauthenticated requests to start, heartbeat, or end a call return 401."""
    assert client.post("/calls", json={"listener_id": SEED_LISTENER_ID}).status_code == 401
    assert client.post("/calls/call_fake/heartbeat").status_code == 401
    assert client.post("/calls/call_fake/end").status_code == 401


@pytest.mark.parametrize(
    "payload,expected_status",
    [
        ({"listener_id": "unknown_listener"}, 404),
        ({"listener_id": ""}, 400),
        ({"listener_id": 123}, 400),
        ({}, 400),
    ],
)
def test_invalid_listener_id_is_rejected(client, payload, expected_status):
    """Unknown or malformed listener IDs are rejected cleanly."""
    headers = _login_and_get_headers(client, SEED_PHONE, topup_rupees=5)
    resp = client.post("/calls", json=payload, headers=headers)
    assert resp.status_code == expected_status


def test_caller_cannot_start_second_active_call(client):
    """Caller cannot start a second call while an active call exists."""
    headers = _login_and_get_headers(client, SEED_PHONE, topup_rupees=5)

    first_resp = client.post("/calls", json={"listener_id": SEED_LISTENER_ID}, headers=headers)
    assert first_resp.status_code == 201
    first_call_id = first_resp.get_json()["call_id"]

    second_resp = client.post("/calls", json={"listener_id": SEED_LISTENER_ID}, headers=headers)
    assert second_resp.status_code == 409
    assert "active call" in second_resp.get_json()["message"].lower()

    # Ending the first call allows starting a new call afterward.
    assert client.post(f"/calls/{first_call_id}/end", headers=headers).status_code == 200
    third_resp = client.post("/calls", json={"listener_id": SEED_LISTENER_ID}, headers=headers)
    assert third_resp.status_code == 201


def test_heartbeat_works_within_first_minute_without_extra_charge(client, temp_db_path):
    """Heartbeats within minute 1 update last_heartbeat_at without an extra charge."""
    headers = _login_and_get_headers(client, SEED_PHONE, topup_rupees=10)

    start_resp = client.post("/calls", json={"listener_id": SEED_LISTENER_ID}, headers=headers)
    assert start_resp.status_code == 201
    call_id = start_resp.get_json()["call_id"]

    # Backdate started_at by 12 seconds (still within prepaid minute 1).
    earlier_iso = (utc_now() - timedelta(seconds=12)).isoformat()
    conn = sqlite3.connect(temp_db_path)
    try:
        conn.execute("UPDATE calls SET started_at = ? WHERE id = ?;", (earlier_iso, call_id))
        conn.commit()
    finally:
        conn.close()

    hb1 = client.post(f"/calls/{call_id}/heartbeat", headers=headers)
    assert hb1.status_code == 200
    hb1_data = hb1.get_json()
    assert hb1_data["call_id"] == call_id
    assert hb1_data["status"] == "active"
    assert hb1_data["elapsed_seconds"] >= 12
    assert hb1_data["billed_minutes"] == 1

    hb2 = client.post(f"/calls/{call_id}/heartbeat", headers=headers)
    assert hb2.status_code == 200
    assert hb2.get_json()["last_heartbeat_at"] >= hb1_data["last_heartbeat_at"]
    assert hb2.get_json()["billed_minutes"] == 1

    # Only minute 1 (₹1 = 100 paise) should be deducted; ₹9 (900 paise) remains.
    wallet_data = client.get("/wallet", headers=headers).get_json()
    assert wallet_data["balance_paise"] == 900


def test_heartbeat_for_ended_call_is_rejected(client):
    """Sending a heartbeat after a call has ended must be rejected."""
    headers = _login_and_get_headers(client, SEED_PHONE, topup_rupees=5)
    call_id = client.post(
        "/calls", json={"listener_id": SEED_LISTENER_ID}, headers=headers
    ).get_json()["call_id"]

    assert client.post(f"/calls/{call_id}/end", headers=headers).status_code == 200

    hb_resp = client.post(f"/calls/{call_id}/heartbeat", headers=headers)
    assert hb_resp.status_code == 409
    assert "ended" in hb_resp.get_json()["message"].lower()


def test_caller_cannot_access_another_callers_call(client):
    """One caller cannot send heartbeats or end another caller's call."""
    caller1_headers = _login_and_get_headers(client, SEED_PHONE, topup_rupees=5)
    caller2_headers = _login_and_get_headers(client, SECOND_PHONE, topup_rupees=5)

    call_id = client.post(
        "/calls", json={"listener_id": SEED_LISTENER_ID}, headers=caller1_headers
    ).get_json()["call_id"]

    assert client.post(f"/calls/{call_id}/heartbeat", headers=caller2_headers).status_code == 403
    assert client.post(f"/calls/{call_id}/end", headers=caller2_headers).status_code == 403


def test_caller_can_end_call_and_repeated_end_preserves_ended_at(client, temp_db_path):
    """Ending an active call sets ended_at; repeated end calls do not overwrite it."""
    headers = _login_and_get_headers(client, SEED_PHONE, topup_rupees=5)
    call_id = client.post(
        "/calls", json={"listener_id": SEED_LISTENER_ID}, headers=headers
    ).get_json()["call_id"]

    end1 = client.post(f"/calls/{call_id}/end", headers=headers)
    assert end1.status_code == 200
    end1_data = end1.get_json()
    assert end1_data["status"] == "ended"
    assert end1_data["already_ended"] is False
    assert end1_data["ended_at"] is not None

    end2 = client.post(f"/calls/{call_id}/end", headers=headers)
    assert end2.status_code == 200
    end2_data = end2.get_json()
    assert end2_data["status"] == "ended"
    assert end2_data["already_ended"] is True
    assert end2_data["ended_at"] == end1_data["ended_at"]

    conn = sqlite3.connect(temp_db_path)
    try:
        db_row = conn.execute(
            "SELECT status, ended_at FROM calls WHERE id = ?;",
            (call_id,),
        ).fetchone()
    finally:
        conn.close()

    assert db_row == ("ended", end1_data["ended_at"])

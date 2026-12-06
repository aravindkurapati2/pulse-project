"""Automated tests for Stage 3 OTP authentication and Bearer token helpers."""

import sqlite3
from datetime import timedelta

import pytest
from flask import g, jsonify

from app import create_app
from app.auth import require_auth
from app.auth.security import hash_auth_token, utc_now
from app.database import init_db

SEED_PHONE = "+910000000001"


@pytest.fixture()
def temp_db_path(tmp_path):
    """Provide an isolated temporary SQLite file path for each test."""
    return tmp_path / "test_pulse.db"


@pytest.fixture()
def app(temp_db_path):
    """Create a Flask test app backed by a temporary SQLite database."""
    test_app = create_app(
        config_overrides={
            "TESTING": True,
            "APP_ENV": "development",
            "IS_PRODUCTION": False,
            "EXPOSE_DEV_OTP": True,
            "DATABASE_PATH": str(temp_db_path),
        }
    )

    @test_app.get("/protected-test")
    @require_auth
    def protected_test_route():
        return jsonify({"ok": True, "user": g.current_user}), 200

    return test_app


@pytest.fixture()
def client(app):
    """Return a Flask test client."""
    return app.test_client()


def test_seeded_caller_exists_without_duplicates_on_reinit(app, temp_db_path):
    """Re-initializing the database should keep exactly one seeded caller."""
    with app.app_context():
        init_db()
        init_db()

    conn = sqlite3.connect(temp_db_path)
    try:
        rows = conn.execute(
            "SELECT phone, role FROM users WHERE phone = ?;",
            (SEED_PHONE,),
        ).fetchall()
    finally:
        conn.close()

    assert rows == [(SEED_PHONE, "caller")]


def test_otp_request_and_verification_success(client, temp_db_path):
    """Requesting and verifying a valid OTP issues a hashed Bearer token."""
    req_resp = client.post("/auth/otp/request", json={"phone": SEED_PHONE})
    assert req_resp.status_code == 200
    req_data = req_resp.get_json()
    assert req_data["phone"] == SEED_PHONE
    assert req_data["expires_in_seconds"] == 300
    otp_code = req_data["dev_otp"]
    assert len(otp_code) == 6 and otp_code.isdigit()

    # Verify the OTP is stored hashed, not as plain text.
    conn = sqlite3.connect(temp_db_path)
    try:
        otp_row = conn.execute(
            "SELECT code_hash, used_at FROM otp_codes ORDER BY id DESC LIMIT 1;"
        ).fetchone()
    finally:
        conn.close()
    assert otp_row is not None
    assert otp_row[0] != otp_code
    assert otp_row[1] is None

    verify_resp = client.post(
        "/auth/otp/verify",
        json={"phone": SEED_PHONE, "code": otp_code},
    )
    assert verify_resp.status_code == 200
    verify_data = verify_resp.get_json()
    assert verify_data["token_type"] == "Bearer"
    assert isinstance(verify_data["token"], str) and len(verify_data["token"]) >= 32
    assert verify_data["user"]["phone"] == SEED_PHONE

    # Verify the session token is stored hashed and OTP is marked used.
    conn = sqlite3.connect(temp_db_path)
    try:
        used_at = conn.execute(
            "SELECT used_at FROM otp_codes ORDER BY id DESC LIMIT 1;"
        ).fetchone()[0]
        session_row = conn.execute(
            "SELECT token_hash FROM auth_sessions ORDER BY id DESC LIMIT 1;"
        ).fetchone()
    finally:
        conn.close()
    assert used_at is not None
    assert session_row[0] == hash_auth_token(verify_data["token"])
    assert session_row[0] != verify_data["token"]


def test_incorrect_otp_is_rejected(client):
    """Submitting a wrong 6-digit OTP returns 401."""
    req_resp = client.post("/auth/otp/request", json={"phone": SEED_PHONE})
    otp_code = req_resp.get_json()["dev_otp"]
    wrong_code = "000000" if otp_code != "000000" else "999999"

    verify_resp = client.post(
        "/auth/otp/verify",
        json={"phone": SEED_PHONE, "code": wrong_code},
    )
    assert verify_resp.status_code == 401
    assert "Invalid OTP" in verify_resp.get_json()["message"]


def test_expired_otp_is_rejected(client, temp_db_path):
    """An OTP past its 5-minute expiration window must be rejected."""
    req_resp = client.post("/auth/otp/request", json={"phone": SEED_PHONE})
    otp_code = req_resp.get_json()["dev_otp"]

    expired_iso = (utc_now() - timedelta(minutes=1)).isoformat()
    conn = sqlite3.connect(temp_db_path)
    try:
        conn.execute("UPDATE otp_codes SET expires_at = ?;", (expired_iso,))
        conn.commit()
    finally:
        conn.close()

    verify_resp = client.post(
        "/auth/otp/verify",
        json={"phone": SEED_PHONE, "code": otp_code},
    )
    assert verify_resp.status_code == 401
    assert "expired" in verify_resp.get_json()["message"].lower()


def test_reusing_otp_is_rejected(client):
    """An OTP cannot be verified a second time after successful verification."""
    req_resp = client.post("/auth/otp/request", json={"phone": SEED_PHONE})
    otp_code = req_resp.get_json()["dev_otp"]

    first_resp = client.post(
        "/auth/otp/verify",
        json={"phone": SEED_PHONE, "code": otp_code},
    )
    assert first_resp.status_code == 200

    second_resp = client.post(
        "/auth/otp/verify",
        json={"phone": SEED_PHONE, "code": otp_code},
    )
    assert second_resp.status_code == 401
    assert "already been used" in second_resp.get_json()["message"].lower()


def test_max_verification_attempts_blocks_further_tries(client):
    """After 5 wrong attempts, even the correct OTP must be rejected."""
    req_resp = client.post("/auth/otp/request", json={"phone": SEED_PHONE})
    otp_code = req_resp.get_json()["dev_otp"]
    wrong_code = "000000" if otp_code != "000000" else "999999"

    for attempt in range(1, 5):
        resp = client.post(
            "/auth/otp/verify",
            json={"phone": SEED_PHONE, "code": wrong_code},
        )
        assert resp.status_code == 401, f"Expected 401 on attempt {attempt}"

    fifth_resp = client.post(
        "/auth/otp/verify",
        json={"phone": SEED_PHONE, "code": wrong_code},
    )
    assert fifth_resp.status_code == 429

    sixth_with_correct = client.post(
        "/auth/otp/verify",
        json={"phone": SEED_PHONE, "code": otp_code},
    )
    assert sixth_with_correct.status_code == 429
    assert "maximum verification attempts" in sixth_with_correct.get_json()["message"].lower()


def test_bearer_token_authentication_success(client):
    """A valid Bearer token grants access to protected routes."""
    otp_code = client.post("/auth/otp/request", json={"phone": SEED_PHONE}).get_json()["dev_otp"]
    token = client.post(
        "/auth/otp/verify",
        json={"phone": SEED_PHONE, "code": otp_code},
    ).get_json()["token"]

    headers = {"Authorization": f"Bearer {token}"}

    me_resp = client.get("/auth/me", headers=headers)
    assert me_resp.status_code == 200
    assert me_resp.get_json()["user"]["phone"] == SEED_PHONE

    protected_resp = client.get("/protected-test", headers=headers)
    assert protected_resp.status_code == 200
    assert protected_resp.get_json()["ok"] is True
    assert protected_resp.get_json()["user"]["phone"] == SEED_PHONE


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "InvalidFormat token123"},
        {"Authorization": "Bearer "},
        {"Authorization": "Bearer definitely-invalid-token"},
    ],
)
def test_invalid_or_missing_bearer_token_rejected(client, headers):
    """Missing, malformed, or unknown Bearer tokens must return 401."""
    me_resp = client.get("/auth/me", headers=headers)
    assert me_resp.status_code == 401

    protected_resp = client.get("/protected-test", headers=headers)
    assert protected_resp.status_code == 401


def test_invalid_phone_and_malformed_requests_rejected(client):
    """Invalid phones and non-JSON payloads return 400."""
    bad_phone = client.post("/auth/otp/request", json={"phone": "12345"})
    assert bad_phone.status_code == 400

    non_json = client.post(
        "/auth/otp/request",
        data="not-json",
        content_type="text/plain",
    )
    assert non_json.status_code == 400

    bad_code = client.post(
        "/auth/otp/verify",
        json={"phone": SEED_PHONE, "code": "abc"},
    )
    assert bad_code.status_code == 400


def test_production_mode_never_exposes_otp(temp_db_path, caplog):
    """Production mode must not include dev_otp in responses or logs."""
    prod_app = create_app(
        config_overrides={
            "TESTING": True,
            "APP_ENV": "production",
            "DATABASE_PATH": str(temp_db_path),
        }
    )
    prod_client = prod_app.test_client()

    with caplog.at_level("INFO"):
        resp = prod_client.post("/auth/otp/request", json={"phone": SEED_PHONE})

    assert resp.status_code == 200
    body = resp.get_json()
    assert "dev_otp" not in body
    assert "Development OTP" not in caplog.text

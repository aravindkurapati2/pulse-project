"""Automated tests for Stage 4 wallet balance, mock top-ups, and transactions."""

import sqlite3

import pytest

from app import create_app
from app.database import init_db

SEED_PHONE = "+910000000001"
SECOND_PHONE = "+910000000002"


@pytest.fixture()
def temp_db_path(tmp_path):
    """Provide an isolated temporary SQLite database file per test."""
    return tmp_path / "test_wallet_pulse.db"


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


def _login_and_get_headers(client, phone=SEED_PHONE):
    """Authenticate via Stage 3 OTP endpoints and return Bearer headers."""
    otp_resp = client.post("/auth/otp/request", json={"phone": phone})
    assert otp_resp.status_code == 200
    otp_code = otp_resp.get_json()["dev_otp"]

    verify_resp = client.post(
        "/auth/otp/verify",
        json={"phone": phone, "code": otp_code},
    )
    assert verify_resp.status_code == 200
    token = verify_resp.get_json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_seeded_caller_wallet_starts_at_zero(client):
    """Seeded caller +910000000001 starts with ₹0 (0 paise)."""
    headers = _login_and_get_headers(client, SEED_PHONE)
    resp = client.get("/wallet", headers=headers)

    assert resp.status_code == 200
    assert resp.get_json() == {
        "balance_paise": 0,
        "balance_rupees": 0.0,
        "currency": "INR",
    }


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer invalid-token"},
        {"Authorization": "Token something"},
    ],
)
def test_wallet_endpoints_reject_missing_or_invalid_token(client, headers):
    """All wallet endpoints must return 401 for missing or invalid Bearer tokens."""
    assert client.get("/wallet", headers=headers).status_code == 401
    assert client.post("/wallet/topups", json={"amount": 5}, headers=headers).status_code == 401
    assert client.get("/wallet/transactions", headers=headers).status_code == 401


def test_successful_five_rupee_topup_and_transaction_recorded(client, temp_db_path):
    """Topping up ₹5 updates wallet balance to 500 paise and records a credit transaction."""
    headers = _login_and_get_headers(client, SEED_PHONE)

    topup_resp = client.post("/wallet/topups", json={"amount": 5}, headers=headers)
    assert topup_resp.status_code == 201
    body = topup_resp.get_json()
    assert body["balance_paise"] == 500
    assert body["balance_rupees"] == 5.0
    assert body["currency"] == "INR"
    assert body["transaction"]["transaction_type"] == "credit"
    assert body["transaction"]["amount_paise"] == 500
    assert body["transaction"]["amount_rupees"] == 5.0
    assert body["transaction"]["description"] == "Mock wallet top-up"
    assert body["transaction"]["created_at"]

    # Confirm persisted wallet balance and transaction row in SQLite.
    conn = sqlite3.connect(temp_db_path)
    try:
        wallet_balance = conn.execute(
            """
            SELECT wallets.balance_paise
            FROM wallets
            INNER JOIN users ON users.id = wallets.user_id
            WHERE users.phone = ?;
            """,
            (SEED_PHONE,),
        ).fetchone()[0]
        tx_rows = conn.execute(
            "SELECT transaction_type, amount_paise FROM wallet_transactions;"
        ).fetchall()
    finally:
        conn.close()

    assert wallet_balance == 500
    assert tx_rows == [("credit", 500)]

    # Confirm exact Decimal conversion for tricky binary floats like 19.99.
    decimal_resp = client.post("/wallet/topups", json={"amount": 19.99}, headers=headers)
    assert decimal_resp.status_code == 201
    assert decimal_resp.get_json()["balance_paise"] == 2499
    assert decimal_resp.get_json()["balance_rupees"] == 24.99


@pytest.mark.parametrize("bad_amount", [0, 0.0, -5, -0.01])
def test_zero_and_negative_topups_are_rejected(client, bad_amount):
    """Zero and negative top-up amounts must return 400 and leave balance unchanged."""
    headers = _login_and_get_headers(client, SEED_PHONE)

    resp = client.post("/wallet/topups", json={"amount": bad_amount}, headers=headers)
    assert resp.status_code == 400
    assert client.get("/wallet", headers=headers).get_json()["balance_paise"] == 0


@pytest.mark.parametrize(
    "bad_amount",
    [5.123, 1.999, 0.001, "5.123", "abc", "", None, True, False],
)
def test_invalid_decimal_precision_and_malformed_amounts_rejected(client, bad_amount):
    """Amounts with >2 decimal places or non-numeric types must return 400."""
    headers = _login_and_get_headers(client, SEED_PHONE)

    resp = client.post("/wallet/topups", json={"amount": bad_amount}, headers=headers)
    assert resp.status_code == 400
    assert client.get("/wallet", headers=headers).get_json()["balance_paise"] == 0


@pytest.mark.parametrize("large_amount", [100001, 100000000, 1e20])
def test_very_large_topup_is_rejected(client, large_amount):
    """Excessively large top-up amounts must return 400."""
    headers = _login_and_get_headers(client, SEED_PHONE)

    resp = client.post("/wallet/topups", json={"amount": large_amount}, headers=headers)
    assert resp.status_code == 400
    assert client.get("/wallet", headers=headers).get_json()["balance_paise"] == 0


def test_transaction_history_returned_newest_first(client):
    """GET /wallet/transactions returns the user's transactions newest first."""
    headers = _login_and_get_headers(client, SEED_PHONE)

    assert client.post("/wallet/topups", json={"amount": 5}, headers=headers).status_code == 201
    assert client.post("/wallet/topups", json={"amount": 12.5}, headers=headers).status_code == 201
    assert client.post("/wallet/topups", json={"amount": 25}, headers=headers).status_code == 201

    history_resp = client.get("/wallet/transactions", headers=headers)
    assert history_resp.status_code == 200
    txs = history_resp.get_json()["transactions"]

    assert [tx["amount_paise"] for tx in txs] == [2500, 1250, 500]
    assert [tx["transaction_type"] for tx in txs] == ["credit", "credit", "credit"]
    assert all(tx["description"] == "Mock wallet top-up" for tx in txs)


def test_user_cannot_view_another_users_wallet_or_transactions(client):
    """Each user only sees their own wallet and transactions; client IDs are ignored."""
    user1_headers = _login_and_get_headers(client, SEED_PHONE)
    user2_headers = _login_and_get_headers(client, SECOND_PHONE)

    # Top up user 2 with ₹50.
    assert client.post("/wallet/topups", json={"amount": 50}, headers=user2_headers).status_code == 201

    # User 1 tries to spoof user_id=2 via query params and JSON body.
    u1_wallet = client.get("/wallet?user_id=2", headers=user1_headers)
    assert u1_wallet.status_code == 200
    assert u1_wallet.get_json()["balance_paise"] == 0

    u1_txs = client.get("/wallet/transactions?user_id=2&wallet_id=2", headers=user1_headers)
    assert u1_txs.status_code == 200
    assert u1_txs.get_json()["transactions"] == []

    # User 1 tops up ₹5 while attempting to pass user_id=2; only user 1's wallet changes.
    u1_topup = client.post(
        "/wallet/topups",
        json={"amount": 5, "user_id": 2, "wallet_id": 2},
        headers=user1_headers,
    )
    assert u1_topup.status_code == 201
    assert u1_topup.get_json()["balance_paise"] == 500
    assert client.get("/wallet", headers=user2_headers).get_json()["balance_paise"] == 5000


def test_reinitializing_database_preserves_balance_and_prevents_duplicates(app, client, temp_db_path):
    """Restarting/reinitializing DB must not reset balance or create duplicate wallets."""
    headers = _login_and_get_headers(client, SEED_PHONE)
    assert client.post("/wallet/topups", json={"amount": 15}, headers=headers).status_code == 201

    with app.app_context():
        init_db()
        init_db()

    conn = sqlite3.connect(temp_db_path)
    try:
        rows = conn.execute(
            """
            SELECT wallets.id, wallets.balance_paise
            FROM wallets
            INNER JOIN users ON users.id = wallets.user_id
            WHERE users.phone = ?;
            """,
            (SEED_PHONE,),
        ).fetchall()
    finally:
        conn.close()

    assert len(rows) == 1
    assert rows[0][1] == 1500
    assert client.get("/wallet", headers=headers).get_json()["balance_paise"] == 1500


def test_missing_wallet_returns_clear_404_and_negative_balance_constraint(client, temp_db_path):
    """Missing wallet returns 404 and DB constraint blocks negative balances."""
    headers = _login_and_get_headers(client, SEED_PHONE)

    conn = sqlite3.connect(temp_db_path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("UPDATE wallets SET balance_paise = -1;")
        conn.rollback()

        conn.execute(
            """
            DELETE FROM wallets
            WHERE user_id = (SELECT id FROM users WHERE phone = ?);
            """,
            (SEED_PHONE,),
        )
        conn.commit()
    finally:
        conn.close()

    wallet_resp = client.get("/wallet", headers=headers)
    assert wallet_resp.status_code == 404
    assert "not found" in wallet_resp.get_json()["message"].lower()

    topup_resp = client.post("/wallet/topups", json={"amount": 5}, headers=headers)
    assert topup_resp.status_code == 404

    tx_resp = client.get("/wallet/transactions", headers=headers)
    assert tx_resp.status_code == 404

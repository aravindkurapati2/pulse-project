# Pulse — Mobile + Backend Engineering Assessment

Pulse is a full-stack mobile calling and per-minute wallet billing application built with **React Native (Expo SDK 58, JavaScript, Expo Router)**, **Python Flask**, and **SQLite**.

---

## Tech Stack

- **Mobile:** React Native `0.88.1`, Expo SDK `~58.1.1`, JavaScript, Expo Router `~58.0.34`, `expo-secure-store` `~58.0.3`
- **Backend:** Python `3.15`, Flask (`>=3.0,<4.0`), `python-dotenv`, built-in `sqlite3`
- **Testing:** `pytest` (`>=8.0,<9.0`) with isolated temporary SQLite databases

---

## Implemented Features

- **OTP Authentication (`backend/app/auth/`, `mobile/app/index.js`, `mobile/src/context/AuthContext.js`):**
  - E.164 phone validation and cryptographically random 6-digit OTPs valid for 5 minutes.
  - Salted SHA-256 OTP hashes with a 5-attempt lockout limit and single-use enforcement.
  - Cryptographically random Bearer tokens stored as SHA-256 hashes in SQLite and persisted in `expo-secure-store` on mobile.
- **Wallet & Mock Top-Up (`backend/app/wallet/`, `mobile/app/home.js`):**
  - Integer-paise wallet balances (`CHECK (balance_paise >= 0)`).
  - Exact `Decimal` rupee-to-paise validation (positive, up to 2 decimal places, max ₹1,00,000.00 per top-up).
  - Atomic wallet top-ups (`+₹5` quick top-up and custom rupee input) and newest-first transaction history.
- **Call Lifecycle & Server-Side Per-Minute Billing (`backend/app/calls/`, `mobile/app/call.js`):**
  - Seeded listener **Asha** (`listener_asha`).
  - Upfront ₹1 (100 paise) charge for minute 1 when starting a call (`402 Payment Required` if balance < ₹1.00; `409 Conflict` if an active call already exists).
  - Mobile sends `POST /calls/<call_id>/heartbeat` every 15 seconds; the server calculates elapsed duration and charges each started minute (`floor(elapsed_seconds / 60) + 1`) once via SQLite `BEGIN IMMEDIATE` and `UNIQUE (call_id, billable_minute)`.
  - Automatic call termination at the exact start boundary of the first unaffordable minute without negative balances or extra debits.
  - Idempotent manual call ending (`POST /calls/<call_id>/end`) preserving the original `ended_at` timestamp.

---

## Project Directory Structure

```text
pulse project/
├── .gitignore
├── README.md
├── NOTES.md
├── backend/
│   ├── .env.example
│   ├── requirements.txt
│   ├── run.py
│   ├── app/
│   │   ├── __init__.py             # Flask app factory, /health, JSON error handlers
│   │   ├── config.py               # Env config, rate/OTP constants
│   │   ├── database.py             # SQLite schema, indexes, idempotent seeds
│   │   ├── auth/
│   │   │   ├── __init__.py
│   │   │   ├── helpers.py          # Bearer token auth & @require_auth decorator
│   │   │   ├── routes.py           # /auth/otp/request, /auth/otp/verify, /auth/me
│   │   │   └── security.py         # CSPRNG OTP/token generation & SHA-256 hashing
│   │   ├── wallet/
│   │   │   ├── __init__.py
│   │   │   ├── routes.py           # /wallet, /wallet/topups, /wallet/transactions
│   │   │   └── validators.py       # Decimal rupee-to-paise validation
│   │   └── calls/
│   │       ├── __init__.py
│   │       ├── billing.py          # Atomic minute debit & billing summary
│   │       └── routes.py           # /calls, /calls/<id>/heartbeat, /calls/<id>/end
│   └── tests/
│       ├── test_auth.py            # 13 auth tests
│       ├── test_billing.py         # 8 per-minute billing tests
│       ├── test_calls.py           # 12 call lifecycle tests
│       └── test_wallet.py          # 25 wallet & top-up tests
└── mobile/
    ├── .env.example
    ├── app.json                    # Expo config ("scheme": "pulse")
    ├── package.json                # "main": "expo-router/entry"
    ├── app/
    │   ├── _layout.js              # AuthProvider, session restore, protected route guard
    │   ├── index.js                # OTP Login screen
    │   ├── home.js                 # Wallet, top-up, transactions, listener Asha
    │   └── call.js                 # Active/ended call screen with 15s heartbeat
    └── src/
        ├── config.js               # EXPO_PUBLIC_API_BASE_URL resolution
        ├── api/
        │   ├── client.js           # Central fetch wrapper & Bearer header injection
        │   └── pulse.js            # Wallet & call endpoint helpers
        └── context/
            └── AuthContext.js      # SecureStore token persistence & 401 handling
```

---

## Prerequisites

- **Python 3.x** (tested with Python `3.15.2`)
- **Node.js & npm** (tested with Node `v26.14.0`, npm `11.21.3`)
- **Git**
- **Android Studio (Android Emulator)** or **Expo Go** on an Android device

> **Windows PowerShell Note:** If PowerShell blocks `npm` or `npx` (`npm.ps1 cannot be loaded because running scripts is disabled on this system`), use **`npm.cmd`** and **`npx.cmd`** instead.

---

## Seeded Test Data & Development OTP Mode

When the Flask backend initializes SQLite (`backend/app/database.py`), it idempotently seeds:

- **Seeded Caller:**
  - Phone: `+910000000001`
  - Role: `caller`
  - Starting wallet balance: `0` paise (`₹0.00`)
- **Seeded Listener:**
  - ID: `listener_asha`
  - Name: `Asha`
  - Rate: `100` paise (`₹1.00`) per started minute

### How OTP Works in Development Mode

- No real SMS is sent.
- By default (`FLASK_ENV=development`), `EXPOSE_DEV_OTP` is `True`:
  - `POST /auth/otp/request` logs the 6-digit OTP to the Flask console **and** includes `"dev_otp": "123456"` in the JSON response.
  - The mobile Login screen (`mobile/app/index.js`) displays `dev_otp` inside a clearly labeled **Development Helper (Dev Mode Only)** box when running in `__DEV__`.
- When `FLASK_ENV=production`, `IS_PRODUCTION` is `True` and `EXPOSE_DEV_OTP` is `False`—the OTP is **never** returned in API responses or written to logs.

---

## Backend Setup & Run (Windows PowerShell)

From the project root (`C:\Users\aravind\OneDrive\Desktop\pulse project`):

```powershell
# 1. Move into backend/
cd backend

# 2. Create a Python virtual environment (if not already present)
python -m venv .venv

# 3. Install Python dependencies
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 4. (Optional) Create local environment overrides
Copy-Item .env.example .env

# 5. Start the Flask development server
.\.venv\Scripts\python.exe run.py
```

By default, Flask listens on `http://127.0.0.1:5000` and creates `backend/instance/pulse.db` automatically. Verify it is running:

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:5000/health"
# Expected: {"database":"connected","service":"pulse-backend","status":"ok"}
```

---

## Mobile Setup & Run (Windows PowerShell)

From the project root:

```powershell
cd mobile
npm.cmd install
```

### Option A: Android Emulator (Default)

[mobile/src/config.js](file:///c:/Users/aravind/OneDrive/Desktop/pulse%20project/mobile/src/config.js) defaults to **`http://10.0.2.2:5000`** on Android (`10.0.2.2` maps to the Windows host's `127.0.0.1`).

```powershell
npx.cmd expo start --android
```

### Option B: Physical Android Device (Same Wi-Fi)

1. Find your PC's Wi-Fi IPv4 address:
   ```powershell
   ipconfig
   ```
2. In `backend/.env`, set `HOST=0.0.0.0` (instead of `127.0.0.1`) so Flask accepts connections from your local network, then restart Flask.
3. Allow incoming TCP port `5000` in **Windows Defender Firewall** (or create an inbound rule for port `5000` on your Private network profile).
4. Copy `mobile/.env.example` to `mobile/.env` and set your PC's LAN IP (or set the env var in PowerShell before starting Expo):
   ```powershell
   $env:EXPO_PUBLIC_API_BASE_URL="http://192.168.1.XX:5000"
   npx.cmd expo start
   ```
5. Scan the QR code using **Expo Go** on your phone.

---

## Billing Rules Summary

- **Rate:** ₹1.00 (`100` paise) per started minute (`CALL_RATE_PAISE_PER_MINUTE = 100`).
- **Prepaid Minute 1:** Starting a call (`POST /calls`) requires at least ₹1.00 (`100` paise) and immediately deducts `100` paise in one atomic SQLite transaction. Zero-balance start requests return `402 Payment Required` without creating a call.
- **Billable Minute Formula:**
  `billable_minute = floor(elapsed_seconds / 60) + 1`
  - `0–59s` → minute `1` (already prepaid)
  - `60–119s` → minute `2` (`61s` total charge = ₹2.00 / `200` paise)
  - `120–179s` → minute `3`, etc.
- **Auto-Termination on Insufficient Balance:** When a heartbeat crosses into an unpaid minute and the wallet cannot pay `100` paise, no extra debit occurs and the server ends the call (`status: "ended"`, `auto_ended: true`, `end_reason: "insufficient_balance"`) at that unpaid minute's exact start boundary (`started_at + 60s * (minute - 1)`).
- **Manual End:** `POST /calls/<call_id>/end` ends an active call without adding unexpected extra charges and is idempotent on repeat calls.

---

## API Reference

All error responses return JSON:

```json
{
  "error": "Bad Request",
  "message": "Human-readable details",
  "status_code": 400
}
```

Protected routes require header: `Authorization: Bearer <token>`.

### 1. Health Check — `GET /health`
- **200 OK:**
  ```json
  {
    "status": "ok",
    "service": "pulse-backend",
    "database": "connected"
  }
  ```

### 2. Request OTP — `POST /auth/otp/request`
- **Request:**
  ```json
  { "phone": "+910000000001" }
  ```
- **200 OK (development mode):**
  ```json
  {
    "message": "OTP generated successfully.",
    "phone": "+910000000001",
    "expires_in_seconds": 300,
    "dev_otp": "482910"
  }
  ```
- **Errors:** `400` (invalid JSON or non-E.164 phone).

### 3. Verify OTP — `POST /auth/otp/verify`
- **Request:**
  ```json
  { "phone": "+910000000001", "code": "482910" }
  ```
- **200 OK:**
  ```json
  {
    "message": "OTP verified successfully.",
    "token": "<raw-bearer-token>",
    "token_type": "Bearer",
    "expires_at": "2026-12-13T18:00:00+00:00",
    "user": {
      "id": 1,
      "phone": "+910000000001",
      "role": "caller"
    }
  }
  ```
- **Errors:** `400` (invalid format), `401` (wrong/expired/used/missing OTP), `429` (exceeded 5 attempts).

### 4. Authenticated Caller — `GET /auth/me` *(Bearer token required)*
- **200 OK:**
  ```json
  {
    "user": {
      "id": 1,
      "phone": "+910000000001",
      "role": "caller"
    }
  }
  ```

### 5. Wallet Balance — `GET /wallet` *(Bearer token required)*
- **200 OK:**
  ```json
  {
    "balance_paise": 0,
    "balance_rupees": 0.0,
    "currency": "INR"
  }
  ```
- **Errors:** `401`, `404` (wallet not found).

### 6. Mock Top-Up — `POST /wallet/topups` *(Bearer token required)*
- **Request:**
  ```json
  { "amount": 5 }
  ```
- **201 Created:**
  ```json
  {
    "message": "Wallet topped up successfully.",
    "balance_paise": 500,
    "balance_rupees": 5.0,
    "currency": "INR",
    "transaction": {
      "id": 1,
      "transaction_type": "credit",
      "amount_paise": 500,
      "amount_rupees": 5.0,
      "description": "Mock wallet top-up",
      "created_at": "2026-12-06T17:20:03.111264+00:00"
    }
  }
  ```
- **Errors:** `400` (zero, negative, >2 decimals, non-numeric, or >₹1,00,000.00), `401`, `404`.

### 7. Wallet Transactions — `GET /wallet/transactions` *(Bearer token required)*
- **200 OK:**
  ```json
  {
    "currency": "INR",
    "transactions": [
      {
        "id": 1,
        "transaction_type": "credit",
        "amount_paise": 500,
        "amount_rupees": 5.0,
        "description": "Mock wallet top-up",
        "created_at": "2026-12-06T17:20:03.111264+00:00"
      }
    ]
  }
  ```

### 8. Start Call — `POST /calls` *(Bearer token required)*
- **Request:**
  ```json
  { "listener_id": "listener_asha" }
  ```
- **201 Created:**
  ```json
  {
    "call_id": "call_7330d29b02b942929a346d33fd0ef811",
    "status": "active",
    "listener": {
      "id": "listener_asha",
      "name": "Asha"
    },
    "started_at": "2026-12-06T17:51:43.415035+00:00",
    "last_heartbeat_at": "2026-12-06T17:51:43.415035+00:00",
    "billed_minutes": 1,
    "total_charged_paise": 100,
    "total_charged_rupees": 1.0,
    "balance_paise": 400,
    "balance_rupees": 4.0,
    "currency": "INR"
  }
  ```
- **Errors:** `400` (missing/invalid `listener_id`), `401`, `402` (insufficient balance < ₹1.00), `404`, `409` (caller already has an active call).

### 9. Call Heartbeat — `POST /calls/<call_id>/heartbeat` *(Bearer token required)*
- **200 OK (active):**
  ```json
  {
    "call_id": "call_7330d29b02b942929a346d33fd0ef811",
    "status": "active",
    "auto_ended": false,
    "started_at": "2026-12-06T17:51:43.415035+00:00",
    "last_heartbeat_at": "2026-12-06T17:51:58.460246+00:00",
    "elapsed_seconds": 15,
    "billed_minutes": 1,
    "total_charged_paise": 100,
    "total_charged_rupees": 1.0,
    "balance_paise": 400,
    "balance_rupees": 4.0,
    "currency": "INR",
    "billing": {
      "rate_paise_per_minute": 100,
      "current_billable_minute": 1,
      "newly_billed_minutes": [],
      "billed_minutes": 1,
      "total_charged_paise": 100
    }
  }
  ```
- **200 OK (auto-ended when balance runs out):** Includes `"status": "ended"`, `"auto_ended": true`, `"end_reason": "insufficient_balance"`, and `"ended_at"`.
- **Errors:** `401`, `403` (not call owner), `404`, `409` (already ended).

### 10. End Call — `POST /calls/<call_id>/end` *(Bearer token required)*
- **200 OK:**
  ```json
  {
    "call_id": "call_7330d29b02b942929a346d33fd0ef811",
    "status": "ended",
    "started_at": "2026-12-06T17:51:43.415035+00:00",
    "last_heartbeat_at": "2026-12-06T17:51:58.460246+00:00",
    "ended_at": "2026-12-06T17:52:05.481286+00:00",
    "elapsed_seconds": 22,
    "already_ended": false,
    "billed_minutes": 1,
    "total_charged_paise": 100,
    "total_charged_rupees": 1.0,
    "balance_paise": 400,
    "balance_rupees": 4.0,
    "currency": "INR"
  }
  ```
  *(Repeated `/end` requests return `"already_ended": true` and keep the original `ended_at`.)*
- **Errors:** `401`, `403`, `404`.

---

## Running Tests & Verification

### Backend Automated Test Suite

Tests run against isolated temporary SQLite databases (`tmp_path`), never touching `backend/instance/pulse.db`:

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

Expected result: **`58 passed`** (`13` auth + `25` wallet + `12` call lifecycle + `8` billing tests).

### Mobile Dependency Check

```powershell
cd mobile
npx.cmd expo install --check
```

Expected result: `Dependencies are up to date`.

---

## Demo Video Checklist

1. **Login:** Launch app with `+910000000001`, tap **Request OTP**, read the dev helper OTP, verify, and land on Home (`₹0.00`). Show session persistence across reload.
2. **Insufficient-Balance Guard & Top-Up:** Tap **Start Call with Asha** at `₹0.00` to show the `402` rejection, then tap **Quick Top-Up +₹5** to update balance to `₹5.00` and show the `CREDIT` transaction.
3. **Start Call & Server Billing:** Tap **Start Call with Asha** (`₹4.00` remaining, minute 1 prepaid). Wait past 15s and 60s to show heartbeat sync updating elapsed duration, billed minutes (`2`), total charged (`₹2.00`), and balance (`₹3.00`).
4. **Manual End:** Tap **End Call**, return Home, and verify the `DEBIT` entries (`Pulse call minute 1`, `Pulse call minute 2`) in Transaction History.
5. **Automatic End on Zero Balance:** Start a call with `₹1.00` remaining (or top up `₹1.00` on a `₹0.00` wallet), let the call cross the 60-second boundary, and show the server automatically ending the call (`auto_ended: true`, `insufficient_balance`) with final balance `₹0.00` and no negative debit.

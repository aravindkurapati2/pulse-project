# Pulse — Engineering Notes & Design Decisions

---

## 1. System Architecture

Pulse uses a client-server architecture where the **Flask + SQLite backend** is the single source of truth for authentication, wallet balances, call state, and billing:

```text
[React Native + Expo Router]
  ├── app/index.js       (OTP Login)
  ├── app/home.js        (Wallet, Top-ups, Transactions, Listener Asha)
  └── app/call.js        (15s Heartbeat Sync, End Call)
           │
           ▼  HTTPS / HTTP + JSON (Authorization: Bearer <token>)
[Flask Application Factory (backend/app/__init__.py)]
  ├── auth_bp   (/auth/otp/request, /auth/otp/verify, /auth/me)
  ├── wallet_bp (/wallet, /wallet/topups, /wallet/transactions)
  └── calls_bp  (/calls, /calls/<id>/heartbeat, /calls/<id>/end)
           │
           ▼  Parameterized SQLite queries + BEGIN IMMEDIATE
[SQLite Database (backend/instance/pulse.db, WAL mode, foreign_keys=ON)]
  ├── users
  ├── otp_codes
  ├── auth_sessions
  ├── wallets
  ├── wallet_transactions
  ├── listeners
  ├── calls
  └── call_charges
```

- **Decoupled mobile networking:** [mobile/src/api/client.js](file:///c:/Users/aravind/OneDrive/Desktop/pulse%20project/mobile/src/api/client.js) has no import dependency on [mobile/src/context/AuthContext.js](file:///c:/Users/aravind/OneDrive/Desktop/pulse%20project/mobile/src/context/AuthContext.js). `AuthContext` registers `getToken` and `onUnauthorized` callbacks via `setAuthHooks()`, avoiding circular imports while automatically clearing invalid/expired sessions on protected `401` responses.

---

## 2. Authentication & Token Security Decisions

- **Salted OTP Storage:** 6-digit OTPs are generated with `secrets.randbelow(1_000_000)` and stored as `SHA-256(salt + ":" + code)` with a unique 16-byte random `code_salt` per challenge (`backend/app/auth/security.py`). Verification uses `hmac.compare_digest` for constant-time comparison.
- **OTP Abuse Controls:** Each OTP expires in 5 minutes (`OTP_EXPIRY_MINUTES = 5`), permits at most 5 verification attempts (`OTP_MAX_ATTEMPTS = 5`), invalidates prior unused OTPs for the same user on re-request, and marks `used_at` atomically (`WHERE id = ? AND used_at IS NULL AND attempts < max_attempts`).
- **Development vs. Production OTP Exposure:** `dev_otp` is returned and logged **only** when `FLASK_ENV` is not `"production"`. Setting `FLASK_ENV=production` disables `EXPOSE_DEV_OTP` so OTPs never appear in API responses or logs.
- **Opaque Bearer Tokens:** Verification issues `secrets.token_urlsafe(32)`. Only its `SHA-256` hash (`token_hash`) is stored in `auth_sessions`, and the raw token is returned once. The mobile app stores it in `expo-secure-store` (native keychain/keystore) and never logs it.
- **No Hardcoded Secrets & Server-Derived Identity:** `Config.SECRET_KEY` reads `SECRET_KEY` from environment variables (falling back to an in-memory `secrets.token_hex(32)` key in dev). Protected endpoints use `@require_auth` (`g.current_user["id"]`) and ignore any client-supplied `user_id` or `wallet_id`.

---

## 3. Wallet Storage in Integer Paise

- All wallet balances (`wallets.balance_paise`) and ledger entries (`wallet_transactions.amount_paise`, `call_charges.amount_paise`) are stored as **integers in paise** (`100` paise = `₹1.00`), preventing binary floating-point rounding drift.
- Top-up input parsing in [backend/app/wallet/validators.py](file:///c:/Users/aravind/OneDrive/Desktop/pulse%20project/backend/app/wallet/validators.py) uses Python's `decimal.Decimal` (never `float * 100`) and rejects booleans, non-finite values, `<= 0`, more than 2 decimal places, and amounts exceeding `MAX_TOPUP_PAISE` (`10,000,000` paise = `₹1,00,000.00`).
- Database constraints (`CHECK (balance_paise >= 0)` on `wallets` and `CHECK (amount_paise > 0)` on `wallet_transactions`) enforce ledger integrity even outside application logic.

---

## 4. Billing Algorithm, Concurrency & Idempotency

- **Billable Minute Formula:**
  `billable_minute = floor(elapsed_seconds / 60) + 1`, where `elapsed_seconds` is computed strictly from server UTC timestamps (`utc_now() - parse_utc(started_at)`).
- **Atomic Call Start (`POST /calls`):** Inside `BEGIN IMMEDIATE`, the server verifies no active call exists for the caller, verifies `balance_paise >= 100`, inserts the `calls` row, and debits `100` paise for minute `1`. If the debit fails, the entire transaction rolls back so no unpaid active call is left behind.
- **Serialized Heartbeat Billing (`POST /calls/<call_id>/heartbeat`):**
  1. Acquires a SQLite write lock (`BEGIN IMMEDIATE`), serializing concurrent heartbeats.
  2. Queries already-paid minutes from `call_charges` and iterates sequentially through `1..target_minute`, skipping paid minutes.
  3. Each unpaid minute performs a conditional atomic debit (`UPDATE wallets SET balance_paise = balance_paise - 100 WHERE id = ? AND balance_paise >= 100`), writes a `'debit'` entry to `wallet_transactions` (`"Pulse call minute {m}"`), and records the minute in `call_charges`.
  4. **Database-Level Idempotency:** `call_charges` enforces `UNIQUE (call_id, billable_minute)` and `calls` enforces a partial unique index `idx_calls_one_active_per_caller ON calls (caller_id) WHERE status = 'active'`.
  5. **Auto-Termination:** On the first minute that cannot be paid, no debit occurs and the server ends the call at `started_at + 60s * (minute - 1)`.
- **Mobile Concurrency Guards:**
  - `startingCallRef` (`useRef`) prevents duplicate `POST /calls` requests from rapid double-taps.
  - `heartbeatInFlightRef` prevents overlapping heartbeats.
  - `callEndedRef` + `endingInFlightRef` stop timers and prevent duplicate `POST /calls/<id>/end` requests.

---

## 5. Why Billing Is Controlled by the Backend

Client clocks, app state, and network requests can be paused, manipulated, or duplicated by users or flaky mobile connections. Keeping elapsed-time calculation, wallet deductions, and auto-termination on the Flask + SQLite backend ensures:
- Tampered client timestamps or balances cannot affect charges.
- Force-closing the mobile app cannot bypass already-started minutes on reconnect/end.
- Overlapping or retried requests cannot double-charge a minute or drive a balance negative.

---

## 6. Known Limitations & Future Improvements

- **Single Seeded Listener:** Only `listener_asha` (`Asha`) is seeded; a production app would expose `GET /listeners` with availability status and dynamic rates.
- **Mock Auth & Top-Up:** OTPs are not sent via an SMS provider (`dev_otp` in dev mode), and top-ups are mocked without a payment gateway or webhook signature verification.
- **No Refresh Tokens / Rate Limiting:** Auth sessions use long-lived opaque Bearer tokens (`168` hours) without refresh rotation, logout revocation endpoint, or IP/phone rate limiting on `/auth/otp/request`.
- **Single-Node SQLite Locking:** `BEGIN IMMEDIATE` works well for single-process SQLite, whereas high multi-worker concurrency in production would benefit from PostgreSQL with `SELECT ... FOR UPDATE`.
- **Automated Mobile Tests & Web CORS:** Automated tests cover all 58 backend cases (`pytest`), while mobile UI relies on Metro bundle compilation, `expo install --check`, and manual emulator/device testing. `Flask-CORS` is not installed for browser-based Expo Web testing.
- **Leftover Blank Template Files:** Unused `mobile/App.js` and `mobile/index.js` remain from initial Expo setup (`package.json` points to `expo-router/entry`).

---

## 7. AI Assistance & Manual Verification

### AI-Generated Test Issue I Identified and Manually Corrected

- **File:** [backend/tests/test_billing.py](file:///c:/Users/aravind/OneDrive/Desktop/pulse%20project/backend/tests/test_billing.py)
- **What went wrong:** The AI-generated `clock` test fixture mocked `app.calls.routes.utc_now` with `FakeClock`, but it did not mock `app.wallet.routes.utc_now`. As a result, call billing used `FakeClock` while wallet top-ups used real UTC time, causing incorrect transaction ordering in `test_starting_call_with_five_rupees_charges_one_rupee`.
- **My manual correction:** I personally identified the clock mismatch in the test fixture and manually added:
  ```python
  monkeypatch.setattr("app.wallet.routes.utc_now", fake_clock.now)
  ```
- **Outcome:** This synchronized both clocks in the test setup without changing any billing application logic, and all **58 backend tests** passed afterward (`backend\.venv\Scripts\python.exe -m pytest -v`).

### Verification Summary

- **Backend tests:** `backend\.venv\Scripts\python.exe -m pytest -v` → **58 passed** (isolated `tmp_path` SQLite DBs).
- **Mobile dependency & bundle checks:** `npx.cmd expo install --check` passed (`Dependencies are up to date`), and Metro compiled the Stage 7B Android bundle (`1320 modules`, HTTP `200`).
- **Manual device testing:** Android Emulator UI interactions (OTP login flow, wallet refresh, top-up, live 15s heartbeats, manual end, and auto-end on ₹1 balance) are verified interactively on the emulator/device.

"""Cryptographic and input-validation helpers for OTP and session tokens."""

import hashlib
import hmac
import re
import secrets
from datetime import datetime, timezone

_E164_PHONE_RE = re.compile(r"^\+[1-9]\d{7,14}$")
_SIX_DIGIT_OTP_RE = re.compile(r"^\d{6}$")


def utc_now():
    """Return the current UTC datetime."""
    return datetime.now(timezone.utc)


def parse_utc(timestamp_str):
    """Parse an ISO-8601 UTC timestamp string into an aware datetime."""
    parsed = datetime.fromisoformat(timestamp_str)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def validate_phone(raw_phone):
    """Validate and normalize an E.164 phone number string, or return None."""
    if not isinstance(raw_phone, str):
        return None
    normalized = raw_phone.strip()
    if not _E164_PHONE_RE.match(normalized):
        return None
    return normalized


def validate_otp_code(raw_code):
    """Validate that the submitted OTP code is a 6-digit string."""
    if not isinstance(raw_code, str):
        return None
    normalized = raw_code.strip()
    if not _SIX_DIGIT_OTP_RE.match(normalized):
        return None
    return normalized


def generate_otp_code():
    """Generate a cryptographically random 6-digit OTP string."""
    return f"{secrets.randbelow(1_000_000):06d}"


def hash_otp_code(code, salt=None):
    """Hash a 6-digit OTP using a random per-OTP salt and SHA-256."""
    if salt is None:
        salt = secrets.token_hex(16)
    digest = hashlib.sha256(f"{salt}:{code}".encode("utf-8")).hexdigest()
    return salt, digest


def verify_otp_hash(code, salt, expected_hash):
    """Compare a submitted OTP against its stored salted hash in constant time."""
    _, computed_hash = hash_otp_code(code, salt=salt)
    return hmac.compare_digest(computed_hash, expected_hash)


def generate_auth_token():
    """Generate a cryptographically random URL-safe Bearer token."""
    return secrets.token_urlsafe(32)


def hash_auth_token(token):
    """Hash a Bearer token with SHA-256 for storage and lookup."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()

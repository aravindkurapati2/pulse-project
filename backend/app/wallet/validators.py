"""Validation and safe currency conversion helpers for wallet operations."""

import math
from decimal import Decimal, InvalidOperation


def parse_rupees_to_paise(raw_amount, max_paise=10_000_000):
    """Convert a rupee amount into integer paise without float precision bugs."""
    if raw_amount is None or isinstance(raw_amount, bool):
        return None, "Amount is required and must be a positive number."

    if isinstance(raw_amount, int):
        dec = Decimal(raw_amount)
    elif isinstance(raw_amount, float):
        if not math.isfinite(raw_amount):
            return None, "Amount must be a finite number."
        dec = Decimal(str(raw_amount))
    elif isinstance(raw_amount, str):
        cleaned = raw_amount.strip()
        if not cleaned:
            return None, "Amount is required and must be a positive number."
        try:
            dec = Decimal(cleaned)
        except InvalidOperation:
            return None, "Invalid amount format. Expected a numeric value in rupees."
        if not dec.is_finite():
            return None, "Amount must be a finite number."
    else:
        return None, "Invalid amount type. Expected a numeric value in rupees."

    if dec <= 0:
        return None, "Top-up amount must be greater than zero."

    exponent = dec.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -2:
        return None, "Top-up amount cannot have more than two decimal places."

    paise_dec = dec * 100
    if paise_dec != paise_dec.to_integral_value():
        return None, "Top-up amount cannot have more than two decimal places."

    paise = int(paise_dec)
    if paise <= 0:
        return None, "Top-up amount must be at least 0.01 rupees."

    if paise > max_paise:
        max_rupees = max_paise / 100
        return (
            None,
            f"Top-up amount exceeds the maximum allowed limit of ₹{max_rupees:.2f}.",
        )

    return paise, None


def paise_to_rupees(paise):
    """Convert integer paise to a rounded rupee float for JSON responses."""
    return round(paise / 100, 2)

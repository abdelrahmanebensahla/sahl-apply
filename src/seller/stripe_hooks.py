"""Stripe webhook: checks the signature by hand (no SDK needed) and turns a paid checkout into a package."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any

TOLERANCE_S = 300


class BadSignature(Exception):
    pass


def verify(payload: bytes, header: str, secret: str, now: float | None = None) -> dict[str, Any]:
    """The event, if the Stripe-Signature header matches the payload; raises BadSignature otherwise."""
    if not secret:
        raise BadSignature("STRIPE_WEBHOOK_SECRET is not set")
    parts: dict[str, list[str]] = {}
    for item in header.split(","):
        key, _, value = item.strip().partition("=")
        parts.setdefault(key, []).append(value)
    try:
        stamp = int(parts["t"][0])
    except (KeyError, ValueError) as error:
        raise BadSignature("no timestamp") from error
    if abs((now or time.time()) - stamp) > TOLERANCE_S:
        raise BadSignature("timestamp outside tolerance")
    expected = hmac.new(secret.encode(), f"{stamp}.".encode() + payload, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(expected, sig) for sig in parts.get("v1", [])):
        raise BadSignature("signature mismatch")
    return json.loads(payload)


def paid_checkout(event: dict[str, Any]) -> tuple[str, str, int, str] | None:
    """(email, name, amount in cents, session id) for a paid checkout.session.completed; None for any other event."""
    if event.get("type") != "checkout.session.completed":
        return None
    session = event["data"]["object"]
    if session.get("payment_status") != "paid":
        return None
    details = session.get("customer_details") or {}
    email = details.get("email") or session.get("customer_email") or ""
    return email, details.get("name") or "", int(session.get("amount_total") or 0), session["id"]

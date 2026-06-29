from __future__ import annotations

import io
import secrets
from datetime import datetime, timezone

import qrcode
from telegram import InputFile


def build_order_id() -> str:
    return f"ord_{secrets.token_urlsafe(12)}"


def format_dt(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def seconds_remaining(expires_at: datetime) -> int:
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return max(0, int((expires_at - datetime.now(timezone.utc)).total_seconds()))


def format_countdown(expires_at: datetime) -> str:
    seconds = seconds_remaining(expires_at)
    minutes, remainder = divmod(seconds, 60)
    return f"{minutes:02d}:{remainder:02d}"


def sats_to_btc(sats: int) -> str:
    return f"{sats / 100_000_000:.8f} BTC"


def generate_wallet_qr(wallet_address: str, amount_sats: int | None = None) -> InputFile:
    data = f"bitcoin:{wallet_address}"
    if amount_sats:
        data += f"?amount={amount_sats / 100_000_000:.8f}"
    image = qrcode.make(data)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    buffer.seek(0)
    return InputFile(buffer, filename="payment-qr.png")

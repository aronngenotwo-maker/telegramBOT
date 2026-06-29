from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol

import aiohttp

from bot.config import settings
from bot.models import Order


@dataclass(frozen=True)
class PaymentCheckResult:
    confirmed: bool
    transaction_id: str | None = None
    received_sats: int = 0


class PaymentProvider(Protocol):
    async def expected_sats(self, price_usd: int) -> int:
        ...

    async def check_payment(self, order: Order) -> PaymentCheckResult:
        ...


class BlockstreamPaymentProvider:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")

    async def expected_sats(self, price_usd: int) -> int:
        rate = settings.btc_usd_rate or await self._fetch_btc_usd_rate()
        sats = int((price_usd / rate) * 100_000_000)
        tolerance = max(0.0, min(settings.payment_tolerance_percent, 50.0))
        return int(sats * (1 - tolerance / 100))

    async def check_payment(self, order: Order) -> PaymentCheckResult:
        transactions = await self._get_address_transactions(order.wallet_address)
        created_at_ts = self._timestamp(order.created_at)
        for tx in transactions:
            tx_id = tx.get("txid")
            status = tx.get("status", {})
            if not status.get("confirmed") or not tx_id:
                continue
            block_time = int(status.get("block_time") or 0)
            if block_time and block_time < created_at_ts:
                continue
            received_sats = self._received_sats(tx, order.wallet_address)
            if received_sats >= order.expected_amount_sats:
                return PaymentCheckResult(True, tx_id, received_sats)
        return PaymentCheckResult(False)

    async def _fetch_btc_usd_rate(self) -> float:
        url = "https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd"
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            async with session.get(url) as response:
                response.raise_for_status()
                data = await response.json()
        rate = float(data["bitcoin"]["usd"])
        if rate <= 0:
            raise ValueError("BTC/USD rate must be greater than zero")
        return rate

    async def _get_address_transactions(self, address: str) -> list[dict]:
        url = f"{self.base_url}/address/{address}/txs"
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
            async with session.get(url) as response:
                response.raise_for_status()
                return await response.json()

    @staticmethod
    def _received_sats(tx: dict, wallet_address: str) -> int:
        return sum(int(output.get("value") or 0) for output in tx.get("vout", []) if output.get("scriptpubkey_address") == wallet_address)

    @staticmethod
    def _timestamp(value: datetime) -> int:
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return int(value.timestamp())


class BTCPayPaymentProvider:
    async def expected_sats(self, price_usd: int) -> int:
        raise NotImplementedError("BTCPay support is isolated here. Add invoice creation/checking for your BTCPay instance.")

    async def check_payment(self, order: Order) -> PaymentCheckResult:
        raise NotImplementedError("BTCPay support is isolated here. Add invoice creation/checking for your BTCPay instance.")


def get_payment_provider() -> PaymentProvider:
    provider = settings.payment_provider.lower().strip()
    if provider == "blockstream":
        return BlockstreamPaymentProvider(settings.blockstream_base_url)
    if provider == "btcpay":
        return BTCPayPaymentProvider()
    raise ValueError(f"Unsupported payment provider: {settings.payment_provider}")

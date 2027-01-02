"""The last hour of Coinbase trades over REST, so a restart need not wait an hour for prices."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime
from decimal import Decimal

import aiohttp

from src.data.models import PriceTick

URL = "https://api.exchange.coinbase.com/products/{symbol}/trades"
MAX_PAGES = 200  # 200,000 trades; an ordinary hour has 20,000 to 60,000


async def last_hour(symbol: str, seconds: int) -> list[PriceTick]:
    """Trades of the last ``seconds``, newest first. Public data, no key."""
    oldest = time.time() - seconds
    out: list[PriceTick] = []
    after = None
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as session:
        for _ in range(MAX_PAGES):
            params = {"limit": "1000"} | ({"after": after} if after else {})
            async with session.get(URL.format(symbol=symbol), params=params) as resp:
                if resp.status == 429:
                    await asyncio.sleep(1)
                    continue
                resp.raise_for_status()
                page, after = await resp.json(), resp.headers.get("CB-AFTER")
            for t in page:
                at = datetime.fromisoformat(t["time"].replace("Z", "+00:00"))
                price, size = Decimal(t["price"]), Decimal(t["size"])
                out.append(PriceTick(price=price, volume=size, timestamp=at))
            if not page or not after or out[-1].timestamp.timestamp() < oldest:
                break
            await asyncio.sleep(0.1)
    return out

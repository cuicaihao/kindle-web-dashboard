"""Fetch and cache stock index and FX quotes."""

import json
import logging
import math
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import partial
from http.client import HTTPException
from threading import Lock
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from settings import Settings, StockSettings, load_settings
from weather import utc_now

CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/"
USER_AGENT = "Mozilla/5.0 (compatible; kindle-web-dashboard)"


@dataclass(frozen=True)
class StockQuote:
    symbol: str
    price: float
    previous_close: float | None
    change_percent: float | None
    market_open: bool | None = None


@dataclass(frozen=True)
class StocksSnapshot:
    quotes: tuple[StockQuote, ...]
    updated_at: datetime | None
    upstream_unavailable: bool


def _finite_float(value: object) -> float | None:
    if value is None:
        return None
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Expected a finite numeric quote value")
    return float(value)


def _market_open(meta: dict, now: datetime) -> bool | None:
    state = meta.get("marketState")
    if isinstance(state, str) and state:
        return state == "REGULAR"
    period = meta.get("currentTradingPeriod")
    if isinstance(period, dict):
        regular = period.get("regular")
        if isinstance(regular, dict):
            start = regular.get("start")
            end = regular.get("end")
            if type(start) is int and type(end) is int:
                now_ts = now.astimezone(timezone.utc).timestamp()
                return start <= now_ts < end
    return None


def parse_quote(symbol: str, payload: dict, now: datetime | None = None) -> StockQuote:
    """Validate and normalize a Yahoo Finance v8 chart response."""
    chart = payload.get("chart")
    if not isinstance(chart, dict):
        raise ValueError("Missing chart payload")
    if chart.get("error") is not None:
        raise ValueError(f"Chart API error for {symbol}: {chart['error']}")
    results = chart.get("result")
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        raise ValueError(f"Missing chart result for {symbol}")

    entry = results[0]
    meta = entry.get("meta")
    if not isinstance(meta, dict):
        raise ValueError(f"Missing chart metadata for {symbol}")

    price = _finite_float(meta.get("regularMarketPrice"))
    if price is None:
        closes: list[float] = []
        indicators = entry.get("indicators")
        if isinstance(indicators, dict):
            quote_groups = indicators.get("quote")
            if isinstance(quote_groups, list) and quote_groups and isinstance(quote_groups[0], dict):
                raw_closes = quote_groups[0].get("close")
                if isinstance(raw_closes, list):
                    for item in raw_closes:
                        if item is None:
                            continue
                        if type(item) in (int, float) and math.isfinite(item):
                            closes.append(float(item))
                        else:
                            raise ValueError("Invalid close price in chart series")
        if not closes:
            raise ValueError(f"Missing price for {symbol}")
        price = closes[-1]

    previous_close = _finite_float(meta.get("chartPreviousClose"))
    if previous_close is None:
        previous_close = _finite_float(meta.get("previousClose"))

    change_percent: float | None = None
    if previous_close is not None and previous_close > 0:
        change_percent = ((price - previous_close) / previous_close) * 100.0

    current_time = now if now is not None else utc_now()
    return StockQuote(
        symbol=symbol,
        price=price,
        previous_close=previous_close,
        change_percent=change_percent,
        market_open=_market_open(meta, current_time),
    )


def fetch_quote(symbol: str, settings: StockSettings, now: datetime | None = None) -> StockQuote:
    """Fetch a single symbol's latest quote over HTTPS."""
    query = urlencode({
        "range": "1d",
        "interval": "1d",
        "includePrePost": "false",
    })
    url = f"{CHART_URL}{quote(symbol, safe='')}?{query}"
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    limit = settings.max_response_bytes
    with urlopen(request, timeout=settings.request_timeout_seconds) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError(f"Quote response for {symbol} exceeded the size limit")
    return parse_quote(symbol, json.loads(data), now=now)


class StocksCache:
    def __init__(
        self,
        fetch_symbol: Callable[[str], StockQuote] | None = None,
        now: Callable[[], datetime] = utc_now,
        *,
        settings: Settings | None = None,
    ) -> None:
        resolved = settings or load_settings()
        stock_cfg = resolved.stocks
        self._enabled = stock_cfg.enabled
        self._symbols = stock_cfg.symbols
        self._lifetime = stock_cfg.cache_lifetime
        self._retry_delay = stock_cfg.retry_delay
        self._fetch_symbol = (
            partial(fetch_quote, settings=stock_cfg) if fetch_symbol is None else fetch_symbol
        )
        self._now = now
        self._lock = Lock()
        self._snapshot = StocksSnapshot((), None, False)
        self._next_attempt = datetime.min.replace(tzinfo=timezone.utc)

    def peek(self) -> StocksSnapshot:
        with self._lock:
            return self._snapshot

    def get(self) -> StocksSnapshot:
        with self._lock:
            if not self._enabled or not self._symbols:
                return StocksSnapshot((), None, False)
            current_time = self._now()
            if current_time >= self._next_attempt:
                previous_by_symbol = {item.symbol: item for item in self._snapshot.quotes}
                fetched: dict[str, StockQuote] = {}
                failed = False

                def load(symbol: str) -> tuple[str, StockQuote | None]:
                    try:
                        return symbol, self._fetch_symbol(symbol)
                    except (OSError, HTTPException, ValueError, TypeError, KeyError, OverflowError) as error:
                        logging.warning("Quote update failed for %s: %s", symbol, error)
                        return symbol, None

                with ThreadPoolExecutor(max_workers=min(len(self._symbols), 5)) as pool:
                    for symbol, result in pool.map(load, self._symbols):
                        if result is not None:
                            fetched[symbol] = result
                        else:
                            failed = True

                merged: list[StockQuote] = []
                for symbol in self._symbols:
                    if symbol in fetched:
                        merged.append(fetched[symbol])
                    elif symbol in previous_by_symbol:
                        merged.append(previous_by_symbol[symbol])

                if fetched:
                    updated_at = self._now()
                    self._snapshot = StocksSnapshot(tuple(merged), updated_at, failed)
                    self._next_attempt = updated_at + (self._retry_delay if failed else self._lifetime)
                else:
                    self._snapshot = StocksSnapshot(
                        self._snapshot.quotes, self._snapshot.updated_at, True,
                    )
                    self._next_attempt = self._now() + self._retry_delay
            return self._snapshot

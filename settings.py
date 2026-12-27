"""Load the dashboard's runtime settings from an INI file."""

import re
from configparser import ConfigParser, SectionProxy
from dataclasses import dataclass
from datetime import timedelta
from math import isfinite
from pathlib import Path
from zoneinfo import ZoneInfo

DEFAULT_CONFIG = Path(__file__).with_name("dashboard.ini")
SYMBOL_PATTERN = re.compile(r"^[A-Z0-9^][A-Z0-9.\-^=]{0,14}$")
MAX_STOCK_SYMBOLS = 8
MAX_STOCK_LABEL_LENGTH = 24


@dataclass(frozen=True)
class StockItem:
    symbol: str
    label: str


@dataclass(frozen=True)
class StockSettings:
    enabled: bool = False
    items: tuple[StockItem, ...] = ()
    fx_items: tuple[StockItem, ...] = ()
    cache_lifetime: timedelta = timedelta(seconds=900)
    retry_delay: timedelta = timedelta(seconds=60)
    request_timeout_seconds: float = 5.0
    max_response_bytes: int = 262144

    @property
    def symbols(self) -> tuple[str, ...]:
        seen: set[str] = set()
        result: list[str] = []
        for item in (*self.items, *self.fx_items):
            if item.symbol not in seen:
                seen.add(item.symbol)
                result.append(item.symbol)
        return tuple(result)


@dataclass(frozen=True)
class Settings:
    bind: str
    port: int
    location: str
    latitude: float
    longitude: float
    timezone: ZoneInfo
    clock_interval: timedelta
    page_reload_seconds: int
    forecast_window: timedelta | None
    weather_cache_lifetime: timedelta
    weather_retry_delay: timedelta
    forecast_days: int
    request_timeout_seconds: float
    max_response_bytes: int
    country: str = ""
    stocks: StockSettings = StockSettings()


def load_settings(path: Path = DEFAULT_CONFIG) -> Settings:
    config = ConfigParser(interpolation=None)
    with path.open(encoding="utf-8") as source:
        config.read_file(source)

    server = config["server"]
    location = config["location"]
    dashboard = config["dashboard"]
    weather = config["weather"]

    def positive_int(section: SectionProxy, key: str) -> int:
        value = int(section[key])
        if value <= 0:
            raise ValueError(f"[{section.name}] {key} must be a positive integer")
        return value

    bind = server["bind"].strip()
    port = int(server["port"])
    if not bind or not 0 <= port <= 65535:
        raise ValueError("[server] requires a bind address and a port from 0 through 65535")
    name = location["name"].strip()
    latitude = float(location["latitude"])
    longitude = float(location["longitude"])
    if not name or not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        raise ValueError("[location] requires a name and valid latitude and longitude")
    reload_seconds = positive_int(dashboard, "page_reload_seconds")
    if reload_seconds > 86400:
        raise ValueError("[dashboard] page_reload_seconds must be at most 86400")
    window_key = "forecast_window_hours" if "forecast_window_hours" in dashboard else "hourly_forecast_rows"
    window = dashboard.get(window_key, "auto").strip().lower()
    forecast_window = None if window == "auto" else timedelta(hours=positive_int(dashboard, window_key))
    timeout = float(weather["request_timeout_seconds"])
    if not isfinite(timeout) or timeout <= 0:
        raise ValueError("[weather] request_timeout_seconds must be positive and finite")

    def parse_stocks() -> StockSettings:
        if "stocks" not in config:
            return StockSettings()
        section = config["stocks"]
        enabled = config.getboolean("stocks", "enabled", fallback=False)
        def parse_items(raw: str) -> tuple[StockItem, ...]:
            parsed: list[StockItem] = []
            seen: set[str] = set()
            for part in raw.split(","):
                entry = part.strip()
                if not entry:
                    continue
                raw_symbol, sep, raw_label = entry.partition(":")
                symbol = raw_symbol.strip().upper()
                if not SYMBOL_PATTERN.fullmatch(symbol):
                    raise ValueError(f"[stocks] invalid symbol: {symbol}")
                label = raw_label.strip() if sep and raw_label.strip() else symbol
                if len(label) > MAX_STOCK_LABEL_LENGTH:
                    raise ValueError(f"[stocks] label too long for {symbol}")
                if symbol not in seen:
                    seen.add(symbol)
                    parsed.append(StockItem(symbol=symbol, label=label))
            if len(parsed) > MAX_STOCK_SYMBOLS:
                raise ValueError(f"[stocks] supports at most {MAX_STOCK_SYMBOLS} symbols")
            return tuple(parsed)

        items = parse_items(section.get("symbols", ""))
        fx_items = parse_items(section.get("fx_symbols", ""))
        if enabled and not items and not fx_items:
            raise ValueError("[stocks] enabled requires at least one symbol")

        defaults = StockSettings()
        stock_cache = (
            positive_int(section, "cache_seconds")
            if "cache_seconds" in section
            else int(defaults.cache_lifetime.total_seconds())
        )
        stock_retry = (
            positive_int(section, "retry_seconds")
            if "retry_seconds" in section
            else int(defaults.retry_delay.total_seconds())
        )
        stock_timeout = (
            float(section["request_timeout_seconds"])
            if "request_timeout_seconds" in section
            else defaults.request_timeout_seconds
        )
        if not isfinite(stock_timeout) or stock_timeout <= 0:
            raise ValueError("[stocks] request_timeout_seconds must be positive and finite")
        stock_max_bytes = (
            positive_int(section, "max_response_bytes")
            if "max_response_bytes" in section
            else defaults.max_response_bytes
        )
        return StockSettings(
            enabled=enabled,
            items=items,
            fx_items=fx_items,
            cache_lifetime=timedelta(seconds=stock_cache),
            retry_delay=timedelta(seconds=stock_retry),
            request_timeout_seconds=stock_timeout,
            max_response_bytes=stock_max_bytes,
        )

    return Settings(
        bind=bind,
        port=port,
        location=name,
        latitude=latitude,
        longitude=longitude,
        timezone=ZoneInfo(location["timezone"].strip()),
        clock_interval=timedelta(minutes=positive_int(dashboard, "clock_update_minutes")),
        page_reload_seconds=reload_seconds,
        forecast_window=forecast_window,
        weather_cache_lifetime=timedelta(seconds=positive_int(weather, "cache_seconds")),
        weather_retry_delay=timedelta(seconds=positive_int(weather, "retry_seconds")),
        forecast_days=positive_int(weather, "forecast_days"),
        request_timeout_seconds=timeout,
        max_response_bytes=positive_int(weather, "max_response_bytes"),
        country=location.get("country", "").strip(),
        stocks=parse_stocks(),
    )

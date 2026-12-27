"""Fetch and cache the forecast for the dashboard's configured location."""

import json
import logging
import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from functools import partial
from http.client import HTTPException
from threading import Lock
from urllib.parse import urlencode
from urllib.request import urlopen

from settings import Settings, load_settings

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

CONDITIONS = {
    0: "Clear",
    1: "Mostly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Rime fog",
    51: "Light drizzle",
    53: "Drizzle",
    55: "Heavy drizzle",
    56: "Freezing drizzle",
    57: "Freezing drizzle",
    61: "Light rain",
    63: "Rain",
    65: "Heavy rain",
    66: "Freezing rain",
    67: "Freezing rain",
    71: "Light snow",
    73: "Snow",
    75: "Heavy snow",
    77: "Snow grains",
    80: "Light showers",
    81: "Showers",
    82: "Heavy showers",
    85: "Snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with hail",
    99: "Thunderstorm with heavy hail",
}

# Clear and cloudy conditions share one state. Changes within rain or snow
# are grouped, except for transitions into or out of heavy rain.
FORECAST_GROUPS = {
    **dict.fromkeys((0, 1, 2, 3), ""),
    **dict.fromkeys((45, 48), "Fog"),
    **dict.fromkeys((51, 53, 55, 61, 63, 80, 81), "Rain"),
    **dict.fromkeys((65, 82), "Heavy rain"),
    **dict.fromkeys((56, 57, 66, 67), "Freezing rain"),
    **dict.fromkeys((71, 73, 75, 77, 85, 86), "Snow"),
    95: "Thunderstorms",
    **dict.fromkeys((96, 99), "Thunderstorms with hail"),
}
FORECAST_STEP = timedelta(hours=1)
SHORT_OUTLOOK = timedelta(hours=6)
EXTENDED_OUTLOOK = timedelta(hours=12)
MAX_OUTLOOK_CHANGES = 3
OUTLOOK_PRIORITY = {
    "Thunderstorms with hail": 5,
    "Thunderstorms": 4,
    "Freezing rain": 3,
    "Heavy rain": 3,
    "Rain": 2,
    "Snow": 2,
    "Fog": 2,
}


@dataclass(frozen=True)
class Conditions:
    time: datetime
    temperature: float | None
    code: int | None


@dataclass(frozen=True)
class DailyForecast:
    day: date
    low: float | None
    high: float | None
    sunrise: datetime | None
    sunset: datetime | None
    uv: float | None
    code: int | None = None


@dataclass(frozen=True)
class Forecast:
    current: Conditions
    hourly: tuple[Conditions, ...]
    daily: tuple[DailyForecast, ...]


@dataclass(frozen=True)
class WeatherSnapshot:
    forecast: Forecast | None
    updated_at: datetime | None
    upstream_unavailable: bool


@dataclass(frozen=True)
class ForecastChange:
    time: datetime
    description: str
    group: str = ""
    previous_description: str | None = None


def forecast_changes(
    forecast: Forecast | None, now: datetime, window: timedelta,
) -> tuple[list[ForecastChange], str]:
    """Summarize upcoming weather changes without treating unknowns as dry."""
    if forecast is None:
        return [], "Forecast unavailable."

    events = []
    previous_code = None
    last_time = now
    incomplete = False
    seen_known = False
    if now - FORECAST_STEP < forecast.current.time <= now:
        previous_code = forecast.current.code

    for entry in forecast.hourly:
        if entry.time <= now:
            if FORECAST_GROUPS.get(previous_code) is None and now - FORECAST_STEP < entry.time:
                previous_code = entry.code
            continue
        if entry.time - now > window:
            break
        group = FORECAST_GROUPS.get(entry.code)
        previous_group = FORECAST_GROUPS.get(previous_code)
        seen_known = seen_known or group is not None
        if entry.time - last_time > FORECAST_STEP or group is None:
            incomplete = True
            previous_group = None
        if group is not None and group != previous_group and (group or previous_group):
            before = CONDITIONS.get(previous_code) if previous_group is not None else None
            events.append(ForecastChange(entry.time, CONDITIONS[entry.code], group, before))
        previous_code = entry.code
        last_time = entry.time

    if not seen_known:
        return [], "Forecast unavailable."
    if incomplete or window - (last_time - now) >= FORECAST_STEP:
        return events, "Some forecast hours are unavailable."
    if events:
        return events, ""
    last_group = FORECAST_GROUPS.get(previous_code)
    if last_group:
        return [], f"{last_group} expected to continue."
    return [], "No rain, snow, storms or fog expected."


def weather_outlook(
    forecast: Forecast | None, now: datetime, window: timedelta | None,
) -> tuple[timedelta, list[ForecastChange], str]:
    """Pick the outlook window and keep the highest-priority changes."""
    selected_window = SHORT_OUTLOOK if window is None else window
    events, note = forecast_changes(forecast, now, selected_window)
    if window is None and not events and forecast is not None:
        extended_events, extended_note = forecast_changes(forecast, now, EXTENDED_OUTLOOK)
        if extended_events:
            selected_window, events, note = EXTENDED_OUTLOOK, extended_events, extended_note

    # Stable sorting gives earlier changes precedence when priorities match.
    ranked = sorted(events, key=lambda event: OUTLOOK_PRIORITY.get(event.group, 1), reverse=True)
    selected = sorted(ranked[:MAX_OUTLOOK_CHANGES], key=lambda event: event.time)
    return selected_window, selected, note


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _timestamp(value: object) -> datetime:
    if type(value) is not int:
        raise ValueError("Expected a Unix timestamp")
    return datetime.fromtimestamp(value, timezone.utc)


def _number(value: object) -> float | None:
    if value is None:
        return None
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Expected a finite weather value")
    return float(value)


def _weather_code(code: object) -> int | None:
    if code is not None and type(code) is not int:
        raise ValueError("Expected an integer weather code")
    return code


def _conditions(time: object, temperature: object, code: object) -> Conditions:
    return Conditions(_timestamp(time), _number(temperature), _weather_code(code))


def _rows(group: dict, *fields: str) -> zip:
    columns = [group[field] for field in fields]
    if any(not isinstance(column, list) or not column for column in columns):
        raise ValueError("Expected non-empty weather arrays")
    return zip(*columns, strict=True)


def parse_forecast(payload: dict) -> Forecast:
    current = payload["current"]
    offset = payload["utc_offset_seconds"]
    if type(offset) is not int or abs(offset) >= 86400:
        raise ValueError("Invalid forecast timezone offset")

    hourly = tuple(
        _conditions(*row)
        for row in _rows(payload["hourly"], "time", "temperature_2m", "weather_code")
    )
    if any(first.time >= second.time for first, second in zip(hourly, hourly[1:])):
        raise ValueError("Expected hourly forecasts in chronological order")

    # The API defines daily boundaries with one offset for the response. Use
    # that offset for date labels and keep event times as absolute instants.
    daily = tuple(
        DailyForecast(
            (_timestamp(time) + timedelta(seconds=offset)).date(),
            _number(low),
            _number(high),
            _timestamp(sunrise) if sunrise is not None else None,
            _timestamp(sunset) if sunset is not None else None,
            _number(uv),
            _weather_code(code),
        )
        for time, low, high, sunrise, sunset, uv, code in _rows(
            payload["daily"],
            "time", "temperature_2m_min", "temperature_2m_max",
            "sunrise", "sunset", "uv_index_max", "weather_code",
        )
    )
    return Forecast(
        _conditions(current["time"], current["temperature_2m"], current["weather_code"]),
        hourly,
        daily,
    )


def fetch_forecast(settings: Settings | None = None) -> Forecast:
    settings = settings or load_settings()
    query = urlencode({
        "latitude": settings.latitude,
        "longitude": settings.longitude,
        "timezone": settings.timezone.key,
        "timeformat": "unixtime",
        "temperature_unit": "celsius",
        "forecast_days": settings.forecast_days,
        "current": "temperature_2m,weather_code",
        "hourly": "temperature_2m,weather_code",
        "daily": "temperature_2m_min,temperature_2m_max,sunrise,sunset,uv_index_max,weather_code",
    })
    limit = settings.max_response_bytes
    with urlopen(f"{FORECAST_URL}?{query}", timeout=settings.request_timeout_seconds) as response:
        data = response.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Forecast response exceeded the size limit")
    return parse_forecast(json.loads(data))


class WeatherCache:
    def __init__(
        self,
        fetch: Callable[[], Forecast] | None = None,
        now: Callable[[], datetime] = utc_now,
        *,
        settings: Settings | None = None,
    ) -> None:
        settings = settings or load_settings()
        self._fetch = partial(fetch_forecast, settings) if fetch is None else fetch
        self._lifetime = settings.weather_cache_lifetime
        self._retry_delay = settings.weather_retry_delay
        self._now = now
        self._lock = Lock()
        self._snapshot = WeatherSnapshot(None, None, False)
        self._next_attempt = datetime.min.replace(tzinfo=timezone.utc)

    def get(self) -> WeatherSnapshot:
        with self._lock:
            if self._now() >= self._next_attempt:
                try:
                    forecast = self._fetch()
                except (OSError, HTTPException, ValueError, TypeError, KeyError, OverflowError) as error:
                    logging.warning("Open-Meteo update failed: %s", error)
                    self._snapshot = WeatherSnapshot(
                        self._snapshot.forecast, self._snapshot.updated_at, True
                    )
                    self._next_attempt = self._now() + self._retry_delay
                else:
                    updated_at = self._now()
                    self._snapshot = WeatherSnapshot(forecast, updated_at, False)
                    self._next_attempt = updated_at + self._lifetime
            return self._snapshot

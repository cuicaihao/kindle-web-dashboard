"""Run the Kindle dashboard on a local HTTP server."""

import argparse
from configparser import Error as ConfigError
from datetime import date, datetime, timedelta, timezone
from functools import partial
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from string import Template
from zoneinfo import ZoneInfo

from settings import DEFAULT_CONFIG, Settings, StockItem, load_settings
from stocks import StockQuote, StocksCache, StocksSnapshot
from weather import CONDITIONS, FORECAST_GROUPS, DailyForecast, WeatherCache, WeatherSnapshot, utc_now, weather_outlook

ROOT = Path(__file__).resolve().parent
PUBLIC = ROOT / "public"
UTC_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
MILLISECOND = timedelta(milliseconds=1)
OUTLOOK_ICONS = {
    "Rain": "cloud-rain-fill",
    "Heavy rain": "cloud-rain-fill",
    "Freezing rain": "cloud-sleet-fill",
    "Fog": "cloud-fog2-fill",
    "Thunderstorms": "cloud-lightning-rain-fill",
    "Thunderstorms with hail": "cloud-lightning-rain-fill",
}
CURRENT_EVENT_ICONS = {**OUTLOOK_ICONS, "Snow": "cloud-snow-fill"}
DAY_NIGHT_ICONS = {
    0: ("sun-fill", "moon-stars-fill"),
    1: ("sun-fill", "moon-stars-fill"),
    2: ("cloud-sun-fill", "cloud-moon-fill"),
    3: ("cloud-fill", "cloud-fill"),
}
ASSETS = {
    "/dashboard.css": "text/css; charset=utf-8",
    "/dashboard.js": "text/javascript; charset=utf-8",
    "/diagnostics.html": "text/html; charset=utf-8",
    "/diagnostics.css": "text/css; charset=utf-8",
    "/diagnostics.js": "text/javascript; charset=utf-8",
    "/diagnostics.png": "image/png",
    "/refresh-test.html": "text/html; charset=utf-8",
    "/xhr-check.txt": "text/plain; charset=utf-8",
    "/weather-icons/LICENSE": "text/plain; charset=utf-8",
    **dict.fromkeys(
        (f"/weather-icons/{icon}.png" for pair in DAY_NIGHT_ICONS.values() for icon in pair),
        "image/png",
    ),
    **dict.fromkeys((f"/weather-icons/{icon}.png" for icon in CURRENT_EVENT_ICONS.values()), "image/png"),
}
DASHBOARD = Template((ROOT / "dashboard.html").read_text(encoding="utf-8"))


def _clock(instant: datetime, zone: ZoneInfo) -> str:
    return instant.astimezone(zone).strftime("%H:%M")


def _date(instant: datetime, zone: ZoneInfo) -> str:
    local = instant.astimezone(zone)
    return f"{local:%A}, {local.day} {local:%B %Y}"


def _timezone_label(local: datetime) -> str:
    abbreviation = local.tzname()
    offset = int((local.utcoffset() or timedelta()).total_seconds())
    if abbreviation == "UTC" and not offset:
        return "UTC"
    hours, remainder = divmod(abs(offset), 3600)
    minutes, seconds = divmod(remainder, 60)
    label = f"UTC{'-' if offset < 0 else '+'}{hours}"
    if remainder:
        label += f":{minutes:02d}"
    if seconds:
        label += f":{seconds:02d}"
    return f"{abbreviation} ({label})" if abbreviation else label


def _temperature(value: float | None) -> str:
    return f"{value:.0f}°C" if value is not None else "—"


def _condition(code: int | None) -> str:
    return CONDITIONS.get(code, "Conditions unavailable")


def _weather_icon(name: str | None, css_class: str, size: int, alt: str = "") -> str:
    if name is None:
        return ""
    return (
        f'<img class="{css_class}" src="/weather-icons/{name}.png" '
        f'width="{size}" height="{size}" alt="{escape(alt)}">'
    )


def _condition_icon_name(code: int | None, *, night: bool = False) -> str | None:
    icons = DAY_NIGHT_ICONS.get(code)
    if icons is not None:
        return icons[1] if night else icons[0]
    return CURRENT_EVENT_ICONS.get(FORECAST_GROUPS.get(code))


def _weekly_outlook(days: tuple[DailyForecast, ...], today: date) -> str:
    by_date = {entry.day: entry for entry in days}
    dates = [today + timedelta(days=offset) for offset in range(1, 8)]
    if not any(day in by_date for day in dates):
        return '<p class="outlook-note">Daily forecast unavailable.</p>'

    headings = []
    icons = []
    highs = []
    lows = []
    for day in dates:
        entry = by_date.get(day)
        headings.append(f'<th scope="col" title="{day:%d %b %Y}">{day:%a}</th>')
        code = entry.code if entry else None
        icon = _weather_icon(_condition_icon_name(code), "weekly-icon", 18, _condition(code))
        icons.append(f'<td>{icon or "—"}</td>')
        highs.append(f'<td>{entry.high:.0f}°</td>' if entry and entry.high is not None else "<td>—</td>")
        lows.append(f'<td>{entry.low:.0f}°</td>' if entry and entry.low is not None else "<td>—</td>")
    return (
        '<table class="weekly" aria-labelledby="weekly-title"><thead>'
        '<tr><td>°C</td>' + "".join(headings) + '</tr></thead><tbody>'
        '<tr><th scope="row">Sky</th>' + "".join(icons) + '</tr>'
        '<tr><th scope="row">High</th>' + "".join(highs) + '</tr>'
        '<tr><th scope="row">Low</th>' + "".join(lows) + '</tr></tbody></table>'
    )


def _sun_time(instant: datetime | None, zone: ZoneInfo) -> str:
    return _clock(instant, zone) if instant is not None else "—"


def _today_values(today: DailyForecast | None, zone: ZoneInfo) -> dict[str, str]:
    if today is None:
        return dict.fromkeys(("low", "high", "sunrise", "sunset", "uv"), "—")
    return {
        "low": _temperature(today.low),
        "high": _temperature(today.high),
        "sunrise": _sun_time(today.sunrise, zone),
        "sunset": _sun_time(today.sunset, zone),
        "uv": f"{today.uv:g}" if today.uv is not None else "—",
    }


def _format_quote_price(symbol: str, price: float) -> str:
    if symbol.endswith("=X") and abs(price) < 20:
        return f"{price:.4f}"
    return f"{price:,.2f}"


def _format_stock_change(change_percent: float | None) -> str:
    if change_percent is None:
        return "—"
    rounded = round(change_percent, 2)
    if rounded > 0:
        return f'<span class="change change-up">+{rounded:.2f}%</span>'
    if rounded < 0:
        return f'<span class="change change-down">{rounded:.2f}%</span>'
    return '<span class="change change-flat">0.00%</span>'


def _quote_column(
    title: str,
    title_id: str,
    entries: tuple[StockItem, ...],
    by_symbol: dict[str, StockQuote],
    snapshot: StocksSnapshot | None,
    *,
    closed_label: str,
) -> str:
    present = [by_symbol[entry.symbol] for entry in entries if entry.symbol in by_symbol]
    meta = ""
    if snapshot is not None and present:
        if snapshot.upstream_unavailable:
            meta = ' <span class="stocks-meta">· Stale</span>'
        elif all(item.market_open is False for item in present):
            meta = f' <span class="stocks-meta">· {escape(closed_label)}</span>'

    header = f'<h2 id="{title_id}">{escape(title)}{meta}</h2>'
    if not present:
        return f'{header}<p class="outlook-note">Quotes unavailable.</p>'

    rows = []
    for entry in entries:
        quote_item = by_symbol.get(entry.symbol)
        price = _format_quote_price(entry.symbol, quote_item.price) if quote_item is not None else "—"
        change = _format_stock_change(quote_item.change_percent) if quote_item is not None else "—"
        rows.append(
            f'<tr><th scope="row">{escape(entry.label)}</th>'
            f'<td class="quote-price">{price}</td>'
            f'<td class="quote-change">{change}</td></tr>'
        )
    return (
        f'{header}<table class="quotes" aria-labelledby="{title_id}">'
        '<tbody>' + "".join(rows) + '</tbody></table>'
    )


def _stocks_panel(settings: Settings, snapshot: StocksSnapshot | None) -> str:
    stock_cfg = settings.stocks
    if not stock_cfg.enabled or (not stock_cfg.items and not stock_cfg.fx_items):
        return ""

    quotes = snapshot.quotes if snapshot is not None else ()
    by_symbol = {quote_item.symbol: quote_item for quote_item in quotes}
    if stock_cfg.items and stock_cfg.fx_items:
        left = _quote_column("Stocks", "stocks-title", stock_cfg.items, by_symbol, snapshot, closed_label="Market closed")
        right = _quote_column("FX", "fx-title", stock_cfg.fx_items, by_symbol, snapshot, closed_label="Closed")
        return (
            '<div class="markets-panel">'
            f'<div class="markets-col markets-stocks">{left}</div>'
            f'<div class="markets-col markets-fx">{right}</div>'
            '</div>'
        )
    if stock_cfg.items:
        body = _quote_column("Stocks", "stocks-title", stock_cfg.items, by_symbol, snapshot, closed_label="Market closed")
    else:
        body = _quote_column("FX", "fx-title", stock_cfg.fx_items, by_symbol, snapshot, closed_label="Closed")
    return f'<div class="markets-panel markets-single">{body}</div>'


def render_dashboard(
    now: datetime,
    snapshot: WeatherSnapshot,
    settings: Settings | None = None,
    stocks: StocksSnapshot | None = None,
) -> str:
    settings = settings or load_settings()
    zone = settings.timezone
    forecast = snapshot.forecast
    local_day = now.astimezone(zone).date()
    today = None
    current_icon = ""
    if forecast is None:
        temperature = "—"
        condition = "Weather unavailable"
    else:
        temperature = _temperature(forecast.current.temperature)
        condition = _condition(forecast.current.code)
        today = next((entry for entry in forecast.daily if entry.day == local_day), None)
        night = today is not None and today.sunrise is not None and today.sunset is not None and (
            now < today.sunrise or now >= today.sunset
        )
        current_icon = _weather_icon(_condition_icon_name(forecast.current.code, night=night), "current-icon", 36)

    window, events, outlook_note = weather_outlook(forecast, now, settings.forecast_window)
    hours = window // timedelta(hours=1)
    rows = []
    for event in events:
        local = event.time.astimezone(zone)
        label = f"{local:%H:%M}" if local.date() == local_day else f"{local:%a %H:%M}"
        if local.utcoffset() != local.replace(fold=1 - local.fold).utcoffset():
            label += f" {local:%Z}"
        icon = _weather_icon(OUTLOOK_ICONS.get(event.group), "outlook-icon", 18)
        description = event.description
        if event.previous_description is not None:
            description = f"{event.previous_description} → {description}"
        rows.append(f'<tr><th scope="row">{escape(label)}</th><td>{icon}{escape(description)}</td></tr>')
    outlook = ""
    if rows:
        outlook = '<table class="forecast" aria-labelledby="outlook-title">' + "\n".join(rows) + "</table>"
    if outlook_note:
        outlook += f'<p class="outlook-note">{escape(outlook_note)}</p>'

    updated = snapshot.updated_at
    if updated is None:
        updated_label = "Last successful update: none"
        status = "Weather source unavailable"
    else:
        updated_label = f"Last successful update: {_date(updated, zone)}, {_clock(updated, zone)}"
        status = "Stale weather · source unavailable" if snapshot.upstream_unavailable else ""

    clock_interval = settings.clock_interval
    now_utc = now.astimezone(timezone.utc)
    elapsed = (now_utc - UTC_EPOCH) % clock_interval
    sample_start = now_utc - elapsed
    clock_elapsed_ms = elapsed // MILLISECOND
    clock_interval_ms = clock_interval // MILLISECOND
    reload_ms = timedelta(seconds=settings.page_reload_seconds) // MILLISECOND
    clock_samples = []
    for step in range((reload_ms + clock_elapsed_ms) // clock_interval_ms + 1):
        instant = sample_start + step * clock_interval
        zone_label = _timezone_label(instant.astimezone(zone))
        clock_samples.append(f"{_clock(instant, zone)}|{_date(instant, zone)}|{zone_label}")

    place = f"{settings.location}, {settings.country}" if settings.country else settings.location
    return DASHBOARD.substitute(
        location=escape(settings.location),
        place=escape(place),
        zone_label=escape(_timezone_label(now.astimezone(zone))),
        clock=_clock(now, zone),
        date=_date(now, zone),
        clock_samples=escape(";".join(clock_samples)),
        clock_elapsed_ms=clock_elapsed_ms,
        clock_interval_ms=clock_interval_ms,
        reload_ms=reload_ms,
        reload_seconds=settings.page_reload_seconds,
        current_temperature=temperature,
        current_icon=current_icon,
        condition=condition,
        outlook_title=f"Next {hours} {'hour' if hours == 1 else 'hours'}",
        outlook=outlook,
        weekly_outlook=_weekly_outlook(forecast.daily if forecast else (), local_day),
        stocks_panel=_stocks_panel(settings, stocks),
        updated=updated_label,
        status=f'<p class="status">{status}</p>' if status else "",
        **_today_values(today, zone),
    )


class DashboardHandler(BaseHTTPRequestHandler):
    def __init__(
        self,
        *args,
        weather: WeatherCache,
        settings: Settings,
        stocks: StocksCache | None = None,
        **kwargs,
    ) -> None:
        self.weather = weather
        self.settings = settings
        self.stocks = stocks
        super().__init__(*args, **kwargs)

    def _send(self, content_type: str, body: bytes, *, dynamic: bool = False) -> None:
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if dynamic:
            self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self) -> None:
        path = self.path.partition("?")[0]
        if path == "/":
            snapshot = self.weather.get()
            stocks_snapshot = (
                self.stocks.get()
                if self.stocks is not None and self.settings.stocks.enabled
                else None
            )
            body = render_dashboard(utc_now(), snapshot, self.settings, stocks_snapshot).encode("utf-8")
            self._send("text/html; charset=utf-8", body, dynamic=True)
        elif path in ASSETS:
            self._send(ASSETS[path], (PUBLIC / path[1:]).read_bytes())
        else:
            self.send_error(404)

    def do_HEAD(self) -> None:
        self.do_GET()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--config", type=Path, default=DEFAULT_CONFIG,
        help="Path to a settings file (default: dashboard.ini)",
    )
    parser.add_argument("--bind", help="Override the configured interface address")
    parser.add_argument("--port", type=int, help="Override the configured HTTP port")
    args = parser.parse_args()
    try:
        settings = load_settings(args.config)
    except (OSError, ConfigError, KeyError, ValueError, OverflowError) as error:
        parser.error(f"{args.config}: {error}")
    bind = settings.bind if args.bind is None else args.bind
    port = settings.port if args.port is None else args.port
    handler = partial(
        DashboardHandler,
        weather=WeatherCache(settings=settings),
        stocks=StocksCache(settings=settings),
        settings=settings,
    )
    with ThreadingHTTPServer((bind, port), handler) as server:
        print(f"Kindle dashboard at http://{bind}:{server.server_port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()

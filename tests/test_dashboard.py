import io
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from configparser import ConfigParser
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from dashboard import ASSETS, PUBLIC, main, render_dashboard
from settings import DEFAULT_CONFIG, StockItem, StockSettings, load_settings
from stocks import StockQuote, StocksCache, StocksSnapshot, parse_quote
from weather import WeatherCache, WeatherSnapshot, fetch_forecast, parse_forecast

UTC = timezone.utc


def fixture(start: datetime) -> dict:
    day = start.replace(hour=0, minute=0) - timedelta(hours=11)
    return {
        "utc_offset_seconds": 39600,
        "current": {
            "time": int(start.timestamp()),
            "temperature_2m": 18.8,
            "weather_code": 2,
        },
        "hourly": {
            "time": [int((start + timedelta(hours=hour)).timestamp()) for hour in range(9)],
            "temperature_2m": [20] * 9,
            "weather_code": [0] * 9,
        },
        "daily": {
            "time": [int(day.timestamp()), int((day + timedelta(days=1)).timestamp())],
            "temperature_2m_min": [11, 13],
            "temperature_2m_max": [25, 28],
            "sunrise": [int((day + timedelta(hours=6)).timestamp()), None],
            "sunset": [int((day + timedelta(hours=20)).timestamp()), None],
            "uv_index_max": [5.5, 7],
            "weather_code": [2, 61],
        },
    }


class ForecastTests(unittest.TestCase):
    start = datetime(2026, 12, 26, 10, tzinfo=UTC)

    def test_fetch_requests_today_and_seven_future_days(self):
        payload = fixture(self.start)
        with patch("weather.urlopen", return_value=io.BytesIO(json.dumps(payload).encode())) as request:
            forecast = fetch_forecast()

        url = urlsplit(request.call_args.args[0])
        query = parse_qs(url.query)
        self.assertEqual(url.scheme, "https")
        self.assertEqual(url.netloc, "api.open-meteo.com")
        self.assertEqual(query["latitude"], ["-37.814"])
        self.assertEqual(query["longitude"], ["144.963"])
        self.assertEqual(query["timezone"], ["Australia/Melbourne"])
        self.assertEqual(query["timeformat"], ["unixtime"])
        self.assertEqual(query["forecast_days"], ["8"])
        self.assertIn("weather_code", query["daily"][0].split(","))
        self.assertEqual(request.call_args.kwargs["timeout"], 5)
        self.assertEqual(forecast.current.temperature, 18.8)
        self.assertEqual(forecast.hourly[1].time, self.start + timedelta(hours=1))
        self.assertEqual(forecast.daily[0].day.isoformat(), "2026-12-26")
        self.assertIsNone(forecast.daily[1].sunrise)
        self.assertEqual(forecast.daily[1].code, 61)

    def test_rejects_inconsistent_arrays_and_invalid_values(self):
        for field, value in (
            ("temperature_2m", [20]),
            ("weather_code", [True] * 9),
            ("temperature_2m", [float("inf")] * 9),
            ("time", [int(self.start.timestamp())] * 9),
        ):
            with self.subTest(field=field, value=value):
                payload = fixture(self.start)
                payload["hourly"][field] = value
                with self.assertRaises(ValueError):
                    parse_forecast(payload)

    def test_forecast_rows_cross_midnight_without_showing_old_today_values(self):
        payload = fixture(self.start)
        payload["hourly"]["weather_code"][3] = 61
        forecast = parse_forecast(payload)
        snapshot = WeatherSnapshot(forecast, self.start, False)
        before = render_dashboard(self.start + timedelta(minutes=30), snapshot)
        self.assertIn("<title>Melbourne Weather</title>", before)
        self.assertIn("<h1>Melbourne, Australia ", before)
        self.assertIn('id="clock-zone">AEDT (UTC+11)</span>', before)
        self.assertIn('id="clock">21:30', before)
        self.assertIn("Sat", before)
        self.assertIn("Sun 00:00", before)
        self.assertIn("Today's low</th><td>11°C", before)
        self.assertIn("Sunrise</th><td>06:00", before)
        self.assertRegex(before, r'Sun 00:00</th><td><img [^>]+cloud-rain-fill\.png"[^>]+>Clear → Light rain</td>')
        self.assertIn('<tr><th scope="row">Sun 01:00</th><td>Light rain → Clear</td></tr>', before)
        self.assertEqual(before.partition('<div class="weekly-panel">')[0].count('<tr><th scope="row">'), 7)

        after = render_dashboard(self.start + timedelta(hours=3), snapshot)
        self.assertIn('id="clock">00:00', after)
        self.assertIn("Today's low</th><td>13°C", after)
        self.assertIn("Today's high</th><td>28°C", after)
        self.assertIn("Sunrise</th><td>—", after)

    def test_outlook_groups_drizzle_and_shows_the_conditions_on_each_side(self):
        start = datetime(2026, 12, 27, 0, tzinfo=UTC)
        payload = fixture(start)
        payload["hourly"]["weather_code"] = [0, 51, 53, 51, 1, 2, 0, 95, 0]
        html = render_dashboard(
            start + timedelta(minutes=9), WeatherSnapshot(parse_forecast(payload), start, False),
        )
        self.assertIn('<h2 id="outlook-title">Next 6 hours</h2>', html)
        self.assertIn('class="current-icon" src="/weather-icons/cloud-sun-fill.png" width="36" height="36" alt=""', html)
        self.assertRegex(html, r'12:00</th><td><img class="outlook-icon" src="/weather-icons/cloud-rain-fill\.png" width="18" height="18" alt="">Partly cloudy → Light drizzle</td>')
        self.assertIn('<tr><th scope="row">15:00</th><td>Light drizzle → Mostly clear</td></tr>', html)
        self.assertEqual(html.partition('<div class="weekly-panel">')[0].count('<tr><th scope="row">'), 7)
        self.assertNotIn("Thunderstorm", html)

    def test_outlook_distinguishes_quiet_persistent_weather_and_missing_data(self):
        for current, hours, expected in [
            (0, [3, 1, 2, 0, 1, 0], "No rain, snow, storms or fog expected."),
            (61, [51, 61, 80, 63, 81, 51], "Rain expected to continue."),
            (61, [51, None, 0, 0, 0, 0], "Some forecast hours are unavailable."),
        ]:
            with self.subTest(current=current, hours=hours):
                payload = fixture(self.start)
                payload["current"]["weather_code"] = current
                payload["hourly"]["weather_code"][1:] = hours + [hours[-1]] * 2
                html = render_dashboard(self.start, WeatherSnapshot(parse_forecast(payload), self.start, False))
                self.assertIn(expected, html)
                self.assertIn('<h2 id="outlook-title">Next 6 hours</h2>', html)
                self.assertNotIn('class="forecast"', html)

    def test_outlook_omits_the_previous_label_after_missing_data(self):
        payload = fixture(self.start)
        payload["hourly"]["weather_code"][1:] = [None] + [61] * 7
        html = render_dashboard(self.start, WeatherSnapshot(parse_forecast(payload), self.start, False))
        self.assertRegex(html, r'23:00</th><td><img [^>]+cloud-rain-fill\.png"[^>]+>Light rain</td>')
        self.assertIn("Some forecast hours are unavailable.", html)

    def test_outlook_shows_at_most_three_changes_by_priority_then_time(self):
        payload = fixture(self.start)
        payload["hourly"]["weather_code"][1:7] = [61, 65, 95, 96, 81, 0]
        html = render_dashboard(self.start, WeatherSnapshot(parse_forecast(payload), self.start, False))
        outlook = html.split('aria-labelledby="outlook-title">', 1)[1].split("</table>", 1)[0]
        self.assertEqual(outlook.count('<tr><th scope="row">'), 3)
        self.assertLess(outlook.index("Heavy rain</td>"), outlook.index("Thunderstorm</td>"))
        self.assertLess(outlook.index("Thunderstorm</td>"), outlook.index("Thunderstorm with hail</td>"))
        self.assertNotIn("Light rain</td>", outlook)
        self.assertNotIn("Showers → Clear", outlook)
        self.assertIn('class="outlook-icon" src="/weather-icons/cloud-lightning-rain-fill.png"', outlook)

    def test_outlook_extends_to_twelve_hours_when_changes_start_later(self):
        payload = fixture(self.start)
        payload["hourly"] = {
            "time": [int((self.start + timedelta(hours=hour)).timestamp()) for hour in range(14)],
            "temperature_2m": [20] * 14,
            "weather_code": [0] * 8 + [51, 53, 0, 0, 0, 95],
        }
        snapshot = WeatherSnapshot(parse_forecast(payload), self.start, False)
        html = render_dashboard(self.start, snapshot)
        self.assertIn('<h2 id="outlook-title">Next 12 hours</h2>', html)
        self.assertIn("Light drizzle</td>", html)
        self.assertIn("Drizzle → Clear</td>", html)
        self.assertNotIn("Thunderstorm</td>", html)
        fixed = replace(load_settings(), forecast_window=timedelta(hours=6))
        html = render_dashboard(self.start, snapshot, fixed)
        self.assertIn('<h2 id="outlook-title">Next 6 hours</h2>', html)
        self.assertNotIn("Light drizzle</td>", html)

    def test_current_night_icon_and_selective_outlook_icons(self):
        payload = fixture(self.start)
        payload["current"]["weather_code"] = 0
        payload["hourly"]["weather_code"][1:7] = [45, 0, 71, 0, 0, 0]
        html = render_dashboard(
            self.start, WeatherSnapshot(parse_forecast(payload), self.start, False),
        )
        self.assertIn('class="current-icon" src="/weather-icons/moon-stars-fill.png"', html)
        self.assertRegex(html, r'<td><img [^>]+cloud-fog2-fill\.png"[^>]+>Clear → Fog</td>')
        self.assertIn("<td>Fog → Clear</td>", html)
        self.assertIn("<td>Clear → Light snow</td>", html)
        self.assertNotIn("cloud-snow-fill.png", html)

    def test_weather_icon_assets_are_allowlisted_pngs_with_license(self):
        icons = [path for path in ASSETS if path.startswith("/weather-icons/") and path.endswith(".png")]
        self.assertEqual(len(icons), 10)
        for path in icons:
            with self.subTest(path=path):
                self.assertEqual(ASSETS[path], "image/png")
                self.assertTrue((PUBLIC / path[1:]).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
        license_path = "/weather-icons/LICENSE"
        self.assertEqual(ASSETS[license_path], "text/plain; charset=utf-8")
        self.assertIn("The Bootstrap Authors", (PUBLIC / license_path[1:]).read_text(encoding="utf-8"))

    def test_weekly_outlook_starts_tomorrow_and_renders_seven_days(self):
        payload = fixture(self.start)
        daily = payload["daily"]
        start = daily["time"][0]
        daily.update({
            "time": [start + 86400 * offset for offset in range(9)],
            "temperature_2m_min": [11, 13, 12, None, 11, 11, 11, 11, 11],
            "temperature_2m_max": [25, 28, None, 26, 26, 26, 26, 26, 26],
            "sunrise": [None] * 9,
            "sunset": [None] * 9,
            "uv_index_max": [None] * 9,
            "weather_code": [2, 61, None, 95, 0, 0, 0, 0, 0],
        })
        html = render_dashboard(self.start, WeatherSnapshot(parse_forecast(payload), self.start, False))
        weekly = html.split('<div class="weekly-panel">', 1)[1]
        self.assertIn('<h2 id="weekly-title">Next 7 days</h2>', weekly)
        self.assertEqual(weekly.count('<th scope="col"'), 7)
        self.assertIn('title="27 Dec 2026">Sun</th>', weekly)
        self.assertIn('title="02 Jan 2027">Sat</th>', weekly)
        self.assertNotIn("26 Dec 2026", weekly)
        self.assertNotIn("03 Jan 2027", weekly)
        self.assertIn('alt="Light rain"', weekly)
        self.assertIn('<th scope="row">High</th><td>28°</td><td>—</td>', weekly)
        self.assertIn('<th scope="row">Low</th><td>13°</td><td>12°</td><td>—</td>', weekly)

    def test_clock_samples_follow_midnight_and_daylight_saving(self):
        snapshot = WeatherSnapshot(None, None, True)
        midnight = datetime(2026, 12, 26, 12, 59, tzinfo=UTC)
        html = render_dashboard(midnight, snapshot)
        self.assertIn("23:59|Saturday, 26 December 2026|AEDT (UTC+11);00:00|Sunday, 27 December 2026|AEDT (UTC+11)", html)

        before_fall_back = datetime(2026, 4, 5, 2, 59, tzinfo=ZoneInfo("Australia/Melbourne"))
        html = render_dashboard(before_fall_back, snapshot)
        self.assertIn("02:59|Sunday, 5 April 2026|AEDT (UTC+11);02:00|Sunday, 5 April 2026|AEST (UTC+10)", html)
        winter = render_dashboard(datetime(2026, 7, 1, 0, tzinfo=UTC), snapshot)
        self.assertIn('id="clock-zone">AEST (UTC+10)</span>', winter)

    def test_displays_unavailable_and_stale_states(self):
        blank = render_dashboard(self.start, WeatherSnapshot(None, None, True))
        self.assertIn('id="clock">21:00', blank)
        self.assertNotIn('class="current-icon"', blank)
        self.assertIn("Daily forecast unavailable.", blank)
        self.assertIn("Weather source unavailable", blank)
        self.assertIn("Last successful update: none", blank)

        stale = render_dashboard(
            self.start + timedelta(days=2),
            WeatherSnapshot(parse_forecast(fixture(self.start)), self.start, True),
        )
        self.assertIn("Stale weather", stale)
        self.assertIn("19°C", stale)
        self.assertIn("Last successful update: Saturday, 26 December 2026, 21:00", stale)
        self.assertIn("Forecast unavailable.", stale)
        self.assertIn("Today's low</th><td>—", stale)


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 26, 10, tzinfo=UTC)
        self.forecast = parse_forecast(fixture(self.now))

    def test_reuses_fresh_data_backs_off_and_recovers(self):
        fetch = Mock(side_effect=[self.forecast, TimeoutError("timed out"), self.forecast])
        cache = WeatherCache(fetch, lambda: self.now)
        first = cache.get()
        self.now += timedelta(minutes=14, seconds=59)
        self.assertIs(cache.get(), first)
        fetch.assert_called_once()

        self.now += timedelta(seconds=1)
        with self.assertLogs(level="WARNING"):
            stale = cache.get()
        self.assertTrue(stale.upstream_unavailable)
        self.assertEqual(stale.updated_at, first.updated_at)
        self.assertIs(stale.forecast, first.forecast)

        self.now += timedelta(seconds=59)
        self.assertIs(cache.get(), stale)
        self.assertEqual(fetch.call_count, 2)
        self.now += timedelta(seconds=1)
        recovered = cache.get()
        self.assertFalse(recovered.upstream_unavailable)
        self.assertEqual(recovered.updated_at, self.now)
        self.assertEqual(fetch.call_count, 3)

    def test_initial_failure_has_no_weather_and_waits_to_retry(self):
        fetch = Mock(side_effect=ValueError("invalid response"))
        cache = WeatherCache(fetch, lambda: self.now)
        with self.assertLogs(level="WARNING"):
            first = cache.get()
        self.assertTrue(first.upstream_unavailable)
        self.assertIsNone(first.forecast)
        self.assertIsNone(first.updated_at)
        self.assertIs(cache.get(), first)
        fetch.assert_called_once()

    def test_overlapping_requests_share_one_update(self):
        fetching = Event()
        release_fetch = Event()
        second_started = Event()

        def fetch():
            fetching.set()
            if not release_fetch.wait(timeout=3):
                raise AssertionError("Test did not release the provider")
            return self.forecast

        mock_fetch = Mock(side_effect=fetch)
        cache = WeatherCache(mock_fetch, lambda: self.now)

        def second_get():
            second_started.set()
            return cache.get()

        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(cache.get)
            self.assertTrue(fetching.wait(timeout=3))
            second = pool.submit(second_get)
            self.assertTrue(second_started.wait(timeout=3))
            release_fetch.set()
            self.assertIs(first.result(timeout=3), second.result(timeout=3))
        mock_fetch.assert_called_once()


class SettingsTests(unittest.TestCase):
    def setUp(self):
        tempdir = TemporaryDirectory()
        self.addCleanup(tempdir.cleanup)
        self.path = Path(tempdir.name) / "custom.ini"
        self.config = ConfigParser()
        self.config.read(DEFAULT_CONFIG)
        self.config["server"].update(bind="192.0.2.10", port="8081")
        self.config["location"].update(
            name='Test & <City> "HQ"', country="Test & Land",
            latitude="1.25", longitude="2.5", timezone="UTC",
        )
        self.config["dashboard"].update(clock_update_minutes="2", page_reload_seconds="190", forecast_window_hours="3")
        self.config["weather"].update(
            cache_seconds="10", retry_seconds="3", forecast_days="1",
            request_timeout_seconds="1.5", max_response_bytes="4096",
        )
        self.write_config()
        self.now = datetime(2026, 12, 26, 10, 1, 50, tzinfo=UTC)

    def write_config(self):
        with self.path.open("w", encoding="utf-8") as destination:
            self.config.write(destination)

    def test_custom_config_reaches_provider_cache_and_rendering(self):
        settings = load_settings(self.path)
        with patch("weather.urlopen") as request:
            response = request.return_value.__enter__.return_value
            response.read.return_value = json.dumps(fixture(self.now)).encode()
            cache = WeatherCache(now=lambda: self.now, settings=settings)
            first = cache.get()
            self.now += timedelta(seconds=9)
            self.assertIs(cache.get(), first)
        request.assert_called_once()
        response.read.assert_called_once_with(4097)
        params = parse_qs(urlsplit(request.call_args.args[0]).query)
        self.assertEqual(params["latitude"], ["1.25"])
        self.assertEqual(params["longitude"], ["2.5"])
        self.assertEqual(params["timezone"], ["UTC"])
        self.assertEqual(params["forecast_days"], ["1"])
        self.assertEqual(request.call_args.kwargs["timeout"], 1.5)

        html = render_dashboard(first.updated_at, first, settings)
        self.assertIn('<h1>Test &amp; &lt;City&gt; &quot;HQ&quot;, Test &amp; Land ', html)
        self.assertIn('id="clock-zone">UTC</span>', html)
        self.assertIn('id="clock">10:01', html)
        self.assertIn('data-clock-elapsed-ms="110000"', html)
        self.assertIn('data-clock-interval-ms="120000"', html)
        self.assertIn('data-reload-ms="190000"', html)
        self.assertIn('<noscript><meta http-equiv="refresh" content="190"></noscript>', html)
        self.assertIn("10:00|Saturday, 26 December 2026|UTC;10:02|Saturday, 26 December 2026|UTC", html)
        self.assertIn('<h2 id="outlook-title">Next 3 hours</h2>', html)
        self.assertEqual(html.partition('<div class="weekly-panel">')[0].count('<tr><th scope="row">'), 5)

        self.now += timedelta(seconds=1)
        with patch("weather.urlopen", side_effect=TimeoutError("timed out")) as request:
            with self.assertLogs(level="WARNING"):
                stale = cache.get()
            self.now += timedelta(seconds=2)
            self.assertIs(cache.get(), stale)
            self.now += timedelta(seconds=1)
            with self.assertLogs(level="WARNING"):
                cache.get()
        self.assertTrue(stale.upstream_unavailable)
        self.assertEqual(request.call_count, 2)

    def test_cli_uses_configured_address_and_preserves_explicit_overrides(self):
        cases = [
            ([], ("192.0.2.10", 8081)),
            (["--bind", "127.0.0.1", "--port", "0"], ("127.0.0.1", 0)),
        ]
        for extra, expected in cases:
            argv = ["dashboard.py", "--config", str(self.path), *extra]
            with self.subTest(extra=extra), patch("sys.argv", argv):
                with patch("dashboard.ThreadingHTTPServer") as server, patch("builtins.print"):
                    main()
                address, handler = server.call_args.args
                self.assertEqual(address, expected)
                self.assertEqual(handler.keywords["settings"].page_reload_seconds, 190)

    def test_invalid_timing_is_rejected_before_startup(self):
        self.config["dashboard"]["clock_update_minutes"] = "0"
        self.write_config()
        with self.assertRaisesRegex(ValueError, "clock_update_minutes"):
            load_settings(self.path)

    def test_old_config_keeps_its_forecast_window(self):
        del self.config["dashboard"]["forecast_window_hours"]
        self.config["dashboard"]["hourly_forecast_rows"] = "4"
        self.write_config()
        self.assertEqual(load_settings(self.path).forecast_window, timedelta(hours=4))

    def test_stocks_section_defaults_disabled_when_omitted(self):
        del self.config["stocks"]
        self.write_config()
        settings = load_settings(self.path)
        self.assertFalse(settings.stocks.enabled)
        self.assertEqual(settings.stocks.items, ())
        self.assertEqual(settings.stocks.fx_items, ())

    def test_stocks_section_parses_labels_fx_and_validates_symbols(self):
        self.config["stocks"].update(
            enabled="true",
            symbols=" ^ixic:NASDAQ , aapl , ^IXIC:Dup , ^gspc:S&P 500 ",
            fx_symbols=" audusd=x:AUD/USD , audcny=x:AUD/CNY ",
        )
        self.write_config()
        settings = load_settings(self.path)
        self.assertTrue(settings.stocks.enabled)
        self.assertEqual(
            settings.stocks.items,
            (
                StockItem("^IXIC", "NASDAQ"),
                StockItem("AAPL", "AAPL"),
                StockItem("^GSPC", "S&P 500"),
            ),
        )
        self.assertEqual(
            settings.stocks.fx_items,
            (
                StockItem("AUDUSD=X", "AUD/USD"),
                StockItem("AUDCNY=X", "AUD/CNY"),
            ),
        )
        self.assertEqual(settings.stocks.symbols, ("^IXIC", "AAPL", "^GSPC", "AUDUSD=X", "AUDCNY=X"))

        self.config["stocks"].update(enabled="true", symbols="SPY", fx_symbols="")
        self.write_config()
        self.assertEqual(load_settings(self.path).stocks.fx_items, ())

        for symbols, fx_symbols in (
            ("../etc", ""),
            ("", ""),
            ("A, B, C, D, E, F, G, H, I", ""),
            ("SPY:" + "X" * 25, ""),
            ("SPY", "../fx"),
        ):
            with self.subTest(symbols=symbols, fx_symbols=fx_symbols):
                self.config["stocks"].update(enabled="true", symbols=symbols, fx_symbols=fx_symbols)
                self.write_config()
                with self.assertRaises(ValueError):
                    load_settings(self.path)


def stock_payload(
    *,
    price: float | None = 25187.15,
    prev_close: float = 25029.47,
    closes: list | None = None,
    market_state: str | None = "REGULAR",
    trading_period: dict | None = None,
    error: object = None,
) -> dict:
    meta: dict = {"chartPreviousClose": prev_close}
    if price is not None:
        meta["regularMarketPrice"] = price
    if market_state is not None:
        meta["marketState"] = market_state
    if trading_period is not None:
        meta["currentTradingPeriod"] = trading_period
    return {
        "chart": {
            "error": error,
            "result": [
                {
                    "meta": meta,
                    "indicators": {
                        "quote": [
                            {"close": [25050.0, None, 25187.15] if closes is None else closes},
                        ]
                    },
                }
            ],
        }
    }


class StocksTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 26, 15, tzinfo=UTC)
        self.base_settings = load_settings()

    def test_parse_quote_handles_valid_fallback_market_state_and_errors(self):
        quote = parse_quote("^IXIC", stock_payload(), now=self.now)
        self.assertEqual(quote.symbol, "^IXIC")
        self.assertAlmostEqual(quote.price, 25187.15)
        self.assertAlmostEqual(quote.previous_close, 25029.47)
        self.assertAlmostEqual(quote.change_percent, ((25187.15 - 25029.47) / 25029.47) * 100.0)
        self.assertTrue(quote.market_open)

        now_ts = int(self.now.timestamp())
        fx = parse_quote(
            "AUDUSD=X",
            stock_payload(
                price=None,
                prev_close=0.6200,
                closes=[0.6210, None, 0.6250],
                market_state=None,
                trading_period={"regular": {"start": now_ts - 7200, "end": now_ts - 60}},
            ),
            now=self.now,
        )
        self.assertAlmostEqual(fx.price, 0.6250)
        self.assertFalse(fx.market_open)

        with self.assertRaises(ValueError):
            parse_quote("BAD", stock_payload(error={"code": "Not Found"}))

    def test_stocks_cache_reuses_merges_partial_failure_and_peeks_without_fetch(self):
        stock_cfg = StockSettings(
            enabled=True,
            items=(StockItem("^IXIC", "NASDAQ"),),
            fx_items=(StockItem("AUDUSD=X", "AUD/USD"),),
            cache_lifetime=timedelta(minutes=15),
            retry_delay=timedelta(minutes=1),
        )
        settings = replace(self.base_settings, stocks=stock_cfg)
        nasdaq = StockQuote("^IXIC", 25187.15, 25029.47, 0.63, True)
        audusd = StockQuote("AUDUSD=X", 0.6250, 0.6240, 0.16, True)
        calls = {"^IXIC": 0, "AUDUSD=X": 0}

        def fake_fetch(symbol: str) -> StockQuote:
            calls[symbol] += 1
            if symbol == "AUDUSD=X" and calls[symbol] == 2:
                raise TimeoutError("timed out")
            return nasdaq if symbol == "^IXIC" else audusd

        cache = StocksCache(fake_fetch, lambda: self.now, settings=settings)
        self.assertEqual(cache.peek().quotes, ())
        self.assertEqual(calls, {"^IXIC": 0, "AUDUSD=X": 0})

        first = cache.get()
        self.assertEqual(len(first.quotes), 2)
        self.assertFalse(first.upstream_unavailable)

        self.now += timedelta(minutes=14, seconds=59)
        self.assertIs(cache.get(), first)
        self.assertEqual(calls, {"^IXIC": 1, "AUDUSD=X": 1})

        self.now += timedelta(seconds=1)
        with self.assertLogs(level="WARNING"):
            partial_snap = cache.get()
        self.assertTrue(partial_snap.upstream_unavailable)
        self.assertEqual([item.symbol for item in partial_snap.quotes], ["^IXIC", "AUDUSD=X"])
        self.assertEqual(calls, {"^IXIC": 2, "AUDUSD=X": 2})

        self.now += timedelta(seconds=59)
        self.assertIs(cache.get(), partial_snap)
        self.assertEqual(calls, {"^IXIC": 2, "AUDUSD=X": 2})

    def test_render_dashboard_two_column_stocks_and_fx(self):
        weather_snap = WeatherSnapshot(None, None, True)
        disabled_cfg = replace(self.base_settings, stocks=StockSettings(enabled=False))
        disabled_html = render_dashboard(self.now, weather_snap, disabled_cfg)
        self.assertNotIn('class="markets-panel"', disabled_html)

        enabled_cfg = replace(
            self.base_settings,
            stocks=StockSettings(
                enabled=True,
                items=(
                    StockItem("^IXIC", "NASDAQ"),
                    StockItem("^GSPC", "S&P 500"),
                    StockItem("^AXJO", "S&P/ASX 200"),
                    StockItem("TEST", "<Test & Co>"),
                ),
                fx_items=(
                    StockItem("AUDUSD=X", "AUD/USD"),
                    StockItem("AUDCNY=X", "AUD/CNY"),
                ),
            ),
        )
        cold_html = render_dashboard(self.now, weather_snap, enabled_cfg, StocksSnapshot((), None, True))
        self.assertEqual(cold_html.count("Quotes unavailable."), 2)

        quotes = (
            StockQuote("^IXIC", 25187.15, 25029.47, 0.634, False),
            StockQuote("^GSPC", 7430.93, 7440.60, -0.130, False),
            StockQuote("^AXJO", 9026.90, 9026.90, -0.001, False),
            StockQuote("AUDUSD=X", 0.6250, 0.6240, 0.16, False),
            StockQuote("AUDCNY=X", 4.5612, 4.5700, -0.19, False),
        )
        html = render_dashboard(
            self.now, weather_snap, enabled_cfg, StocksSnapshot(quotes, self.now, False),
        )
        self.assertIn('class="markets-panel"', html)
        self.assertIn('class="markets-col markets-stocks"', html)
        self.assertIn('class="markets-col markets-fx"', html)
        self.assertIn("· Market closed", html)
        self.assertIn("· Closed", html)
        self.assertIn('<th scope="row">NASDAQ</th>', html)
        self.assertIn('<th scope="row">S&amp;P 500</th>', html)
        self.assertIn('<th scope="row">S&amp;P/ASX 200</th>', html)
        self.assertIn('<th scope="row">&lt;Test &amp; Co&gt;</th>', html)
        self.assertIn('<th scope="row">AUD/USD</th>', html)
        self.assertIn('<th scope="row">AUD/CNY</th>', html)
        self.assertIn('<td class="quote-price">25,187.15</td>', html)
        self.assertIn('<td class="quote-price">0.6250</td>', html)
        self.assertIn('<td class="quote-price">4.5612</td>', html)
        self.assertIn('class="change change-up">+0.63%</span>', html)
        self.assertIn('class="change change-down">-0.13%</span>', html)
        self.assertIn('class="change change-flat">0.00%</span>', html)
        self.assertNotIn("-0.00%", html)
        self.assertNotIn("stock-sparkline", html)

        stale_html = render_dashboard(
            self.now, weather_snap, enabled_cfg, StocksSnapshot(quotes, self.now, True),
        )
        self.assertEqual(stale_html.count("· Stale"), 2)

        single_cfg = replace(
            self.base_settings,
            stocks=StockSettings(enabled=True, items=(StockItem("^IXIC", "NASDAQ"),)),
        )
        single_html = render_dashboard(
            self.now, weather_snap, single_cfg, StocksSnapshot(quotes[:1], self.now, False),
        )
        self.assertIn('class="markets-panel markets-single"', single_html)
        self.assertNotIn('id="fx-title"', single_html)

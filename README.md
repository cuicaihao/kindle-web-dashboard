# Kindle Web Dashboard

Turn an old Kindle into a low-power E Ink clock, weather, and market dashboard over local Wi-Fi using its built-in Experimental Browser — no USB cable, no jailbreak, and zero third-party Python dependencies.

Tested on a Kindle Paperwhite 2 (6th generation, firmware 5.12.2.2) and inspired by [JohnBumstead/kindle-dashboard](https://github.com/JohnBumstead/kindle-dashboard).

![Kindle Web Dashboard preview](feature.jpg)

## Quick start

Requires [uv](https://docs.astral.sh/uv/), which pins Python 3.14 via `.python-version` and `pyproject.toml`.

```sh
uv sync

# Local preview -> http://127.0.0.1:8080/
SSL_CERT_FILE=/etc/ssl/cert.pem uv run python dashboard.py

# Serve to a Kindle on the same Wi-Fi -> http://<your-mac-ip>:8080/
SSL_CERT_FILE=/etc/ssl/cert.pem uv run python dashboard.py --bind <your-mac-ip>
```

- On macOS, find `<your-mac-ip>` with `ipconfig getifaddr en0` (or in **System Settings → Wi-Fi**). Pass `--port 8081` to use a different port, and visit `/diagnostics.html` to check browser capabilities.
- You can omit `SSL_CERT_FILE=/etc/ssl/cert.pem` on Linux, with Homebrew Python, or on macOS after installing Python's CA certificates.
- Run this plain-HTTP server only on a trusted local network, and keep the host awake so the Kindle can fetch scheduled reloads.

## Hosting and Kindle options

### Raspberry Pi or home server

The dashboard runs on a Python host; the Kindle only opens its web page. A Raspberry Pi or other always-on Linux host is a natural option, but this deployment has not yet been tested. It requires Python 3.14 and `uv` as shown above. Reserve the host's LAN address in your router and bind the server to an address the Kindle can reach (the default is `127.0.0.1`). Keep the HTTP server on your trusted home network and do not forward its port to the internet.

### Using a Kindle

Jailbreaking is not required: open the dashboard URL from the Kindle's built-in Experimental Browser and bookmark it. This project is a hosted web app, not a Kindle browser extension or native Kindle app. A separate, experimental launcher for jailbroken devices could open the hosted page, but compatibility depends on the exact Kindle model and firmware and is not tested or provided here. Consult current, device-specific [KindleModding guides](https://kindlemodding.org/jailbreaking/) before considering that route.

## Configuration

Edit [dashboard.ini](dashboard.ini) (or pass `--config /path/to/local.ini`) and restart the server to apply changes. CLI `--bind` and `--port` flags take precedence over the file.

- **`[location]`**: City name, optional country, latitude/longitude, and IANA timezone (defaults to Melbourne, Australia).
- **`[dashboard]`**: Clock update cadence (`clock_update_minutes`, default `1`), full-page reload interval (`page_reload_seconds`, default `900`), and `forecast_window_hours` (`auto` starts at 6 hours and extends to 12 when changes arrive later).
- **`[weather]`**: Open-Meteo cache lifetime (`900`s), retry backoff (`60`s), `forecast_days` (`8` for today plus the next 7 days), and request timeout/size limits.
- **`[stocks]`**: Optional two-column Stocks & FX panel (`enabled = true`) configured with comma-separated `SYMBOL` or `SYMBOL:Label` entries. Defaults to `^IXIC:NASDAQ, ^GSPC:S&P 500, ^AXJO:S&P/ASX 200` and `AUDUSD=X:AUD/USD, AUDCNY=X:AUD/CNY`, with independent caching, retry, and request limits.

### macOS certificate troubleshooting

If the dashboard shows `Weather source unavailable` or `Quotes unavailable.` and the terminal logs `CERTIFICATE_VERIFY_FAILED`, launch with `SSL_CERT_FILE=/etc/ssl/cert.pem` (full TLS certificate and hostname verification stays enabled), or run `Install Certificates.command` inside `/Applications/Python 3.x/` ([Python macOS guide](https://docs.python.org/3.14/using/mac.html)).

## Development & docs

Run the automated test suites from the repository root (Node.js 18+ is only required for the browser script tests):

```sh
uv run python -B -m unittest discover -s tests
node --test tests/*.test.cjs
```

- [Architecture](docs/ARCHITECTURE.md) — server-side rendering, caching, weather outlook, and market quotes design
- [Device compatibility](docs/DEVICE_COMPATIBILITY.md) — Kindle test matrix, physical-device checklist, and the original root `index.html` proof of concept
- [Roadmap](docs/ROADMAP.md) — completed milestones and upcoming ideas

## License

Licensed under the [MIT License](LICENSE). Bundled grayscale weather icons are rasterized from [Bootstrap Icons v1.13.1](https://github.com/twbs/icons/tree/v1.13.1) under the [Bootstrap Icons MIT License](public/weather-icons/LICENSE).

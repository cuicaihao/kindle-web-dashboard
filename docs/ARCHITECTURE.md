# Architecture

The Kindle opens a grayscale HTML page over local HTTP. The Python server renders the dashboard at `/` and exposes an explicit list of diagnostic pages and assets from `public/`. The root proof of concept stays in the repository as the record of the initial device test.

## Dashboard design

At startup the server reads [dashboard.ini](../dashboard.ini) and shares the validated settings with the renderer, weather cache and stocks cache. The clock interval, page reload interval, weather cache lifetime and retry delay are configured independently. The settings file sits outside the public asset allowlist.

By default, the weather provider requests current conditions and eight forecast days, including today, from Open-Meteo over HTTPS with certificate verification and a five-second network timeout. After validation, the server caches the result in memory for 15 minutes. Dashboard requests share one cache and refresh operation. On failure, the server keeps any last successful data and waits one minute before another request can trigger a retry. The page shows the last successful update and marks cached weather stale or reports that weather is unavailable on a cold start. Requests to static diagnostics do not fetch weather.

Weather fetches are triggered by requests to the dashboard when the cache is due for an update. The cache starts empty each time the server starts. TLS verification applies to the Mac's requests to Open-Meteo and Yahoo Finance. See the [macOS certificate setup](../README.md#macos-certificate-troubleshooting) if Python cannot load its trusted CA certificates.

The server uses `zoneinfo` and the configured timezone (`Australia/Melbourne` by default) to display the clock, local date and forecasts for the configured location. Daily figures are selected by local date. The weather outlook uses absolute timestamps and displays changes in local time. In auto mode it checks six hours first and extends to 12 only if that reveals a later change. Clear and cloudy weather share one state. Up to three changes are selected by priority and shown in time order. Missing hours are reported separately.

The seven-day outlook uses the next seven local calendar dates, starting tomorrow. Each column shows the provider's daily weather code as a grayscale PNG and lists the high and low temperatures. The same local assets are used for current conditions and selected short-term changes.

When `[stocks]` is enabled, the server fetches stock index and FX quotes from Yahoo Finance's HTTPS chart endpoint using a separate in-memory cache and retry backoff so market-data errors never affect the clock or weather. Configured symbols render side by side in a two-column Stocks & FX panel with percentage change pills.

Each response includes server-formatted clock, date and timezone label samples through its configured reload interval. The ES5 script uses the sample interval and elapsed time to update the display, including at daylight-saving transitions, and reload the page. The defaults are a clock update every minute and a reload every 15 minutes. The script does not request weather or market data, and does not calculate the timezone. Without JavaScript, the rendered page uses the same reload interval in an HTML meta refresh and offers manual refresh.

The dashboard response uses `Cache-Control: no-store`. An already loaded page has enough clock values to run until its scheduled reload. Each reload and new visit requires the Python server to be reachable over the LAN. If Open-Meteo is unreachable while the server is still running, the server can continue rendering the clock and serve the stale or unavailable weather state.

Future location inference must treat the server's public IP as an approximate server location and allow manual overrides.

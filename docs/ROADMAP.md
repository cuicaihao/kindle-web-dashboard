# Roadmap

1. **Browser compatibility.** Preserve the proof of concept and run diagnostics on the target Kindle. Record support for ES5, Date, timers, same-origin XHR, meta refresh, CSS, PNG, browser viewport and idle behavior.
2. **Weather dashboard.** Add a large 24-hour clock, local date, weekday and location. Show current temperature and conditions, daily minimum and maximum, upcoming weather changes, sunrise, sunset and UV index. Use Open-Meteo and expose the last successful weather update, stale data and offline states.
3. **Location.** The INI file configures the city, coordinates and timezone. Evaluate coordinate-based timezone detection, persistent location caching and optional IP-based approximate geolocation independently of Kindle location.
4. **Optional modules.** The two-column Stocks & FX panel is implemented and configurable via `dashboard.ini`. Evaluate additional widgets such as air quality or pollen data and a calendar feed, keeping new modules disabled by default until stable.
5. **Deployment.** Document a stable LAN address through DHCP reservation and a simple macOS startup command. Add optional launchd instructions and cover future Linux and Raspberry Pi setups without requiring Docker.

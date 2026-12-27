# Kindle device compatibility

Target device is the Kindle Paperwhite 2 (6th generation), firmware 5.12.2.2, with a 758 × 1024 grayscale panel. The native Experimental Browser's usable viewport still needs measurement.

| Check | Device status |
| --- | --- |
| Wi-Fi, local HTTP, basic static HTML and inline CSS | Confirmed by opening the original proof of concept |
| External CSS, table layout and PNG | Passed. The sample border, pale gray background, three table cells and three grayscale PNG bands are visible. |
| ES5 script and Date | Passed. The diagnostic script ran, `Array.isArray` worked and `Date` returned a valid timestamp in UTC. |
| setTimeout and setInterval | Passed. The diagnostic recorded one timeout callback and three interval callbacks. |
| Same-origin XMLHttpRequest | Passed. The diagnostic received HTTP 200 and the expected response body. |
| Viewport | The toolbar is visible, the diagnostic tables fit across the photographed viewport, and reaching the refresh link requires vertical scrolling. Usable dimensions in CSS pixels are pending. |
| HTML meta refresh | Pending observation of automatic navigation. |
| Fullscreen availability, sleep and wake behavior | Pending. |

The standalone diagnostic results above are based on two photos from the physical-device test on 27 December 2026 (Melbourne time). The browser displayed `Sat Dec 26 2026 22:51:58 GMT+0000 (UTC)` while the Kindle status bar showed 8:52 AM. Use the configured server-side timezone for the dashboard clock.

## Physical test checklist

1. Start the server in LAN mode using the [README](../README.md). On the same Wi-Fi network, open `http://<your-mac-ip>:8080/diagnostics.html` on the Kindle, substituting the Mac's actual address. Record the model, firmware, test date and whether the device is charging.
2. Find the black border around the CSS sample, the three numbered table cells, and the three-band PNG. Record any missing styles, clipping or need to scroll sideways. Record how much space the browser controls occupy and whether the browser offers a fullscreen control.
3. Watch the script rows for about 10 seconds. A working browser reports a load time for Date, one callback for setTimeout, three callbacks for setInterval, and HTTP 200 with the expected response for XHR. Record the text for each row as it appears.
4. Open **Test meta refresh**. Leave the device untouched. The refresh test page should return to diagnostics in about five seconds. Record the actual result and use the Mac's HTTP server log to correlate the two page loads. Test again after an ordinary reload if the navigation was ambiguous.
5. Leave the diagnostics page open after all script checks finish. Record whether and when the display sleeps, then check whether the browser resumes on the same page when the device wakes. Repeat under the power conditions you expect to use. To test idle behavior with periodic page reloads, reopen the original proof of concept through a public-only directory and check the access log as well as the display.

For the optional last check, prepare a separate directory for the original page, then stop the diagnostics server before reusing port 8080:

```sh
kindle_poc_dir=$(mktemp -d)
cp index.html "$kindle_poc_dir/"
python3 -m http.server 8080 --bind <your-mac-ip> --directory "$kindle_poc_dir"
```

Open `http://<your-mac-ip>:8080/` and look for another document request after about 60 seconds without touching the Kindle.

## Weather dashboard acceptance

### Observed on 27 December 2026

The Paperwhite 2 displayed the current conditions, today's temperature range, sunrise and sunset, peak UV, six hourly forecasts, and the last successful update. These fields fit horizontally in the photographed viewport. The manual refresh link was below the photographed area.

The dashboard showed 10:15 Melbourne time while the Kindle's status bar showed 9:15 AM. The LAN server logged successful dashboard requests at 10:14:30 and 10:15:25. The photo confirms that the dashboard rendered the Melbourne time, and the two requests leave the minute-only update unverified on the device. The 15-minute reload and the sleep and wake checks are still pending.

After the first photo, the dashboard's vertical spacing was reduced. A follow-up photo of the Paperwhite 2 shows the compact layout at 10:23 Melbourne time, with the browser toolbar and full footer visible, including the Refresh link. The device showed 95% battery. The exact viewport in CSS pixels and whether the Kindle was charging were not recorded. This photo predates the centered clock and increased forecast row spacing.

### Layout targets

The follow-up photo suggests the status bar and browser toolbar use about 12% of the 1,024-pixel panel height, leaving about 900 physical pixels for the page. Use 480 × 560 CSS pixels for desktop preview and 480 × 550 CSS pixels for a tighter check. These preview sizes are design targets. The browser viewport in CSS pixels still needs to be measured on the Kindle.

The current stylesheet centers the clock and increases its size and the outlook row spacing when the browser viewport is at least 341 CSS pixels wide and 550 CSS pixels high. On the Kindle, check that the location and timezone fit above the clock and that the weather outlook, seven-day forecast, Stocks & FX panel and full footer are visible with the browser toolbar shown.

### Checks to run on the Kindle

1. Open the dashboard at `/` using the LAN command in the README. Compare the clock with Melbourne local time. Check that the weather, change-based outlook, seven-day forecast, Stocks & FX panel and footer with the Refresh link are visible without scrolling.
2. Keep the screen awake and watch the next minute boundary. Check whether the clock changes without a full-page flash or a new dashboard request in the Mac's server log.
3. With the Kindle awake, wait 15 minutes and check the Mac's log for another `GET /`. Note the screen refresh behavior.
4. In a separate idle test, let the Kindle sleep, wake it, and note whether the browser returns to the dashboard and catches up to the local time.

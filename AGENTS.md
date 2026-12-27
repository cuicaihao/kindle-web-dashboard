# Kindle Web Dashboard

- Inspect Git status and the existing files before editing. Preserve the verified root `index.html` proof of concept.
- Keep Kindle pages readable with JavaScript disabled. Use conservative HTML and CSS, local assets, and ES5 when scripting is needed.
- Use high-contrast grayscale layouts that fit the native browser viewport. Avoid animation and frequent full-page refreshes.
- Keep external requests, timezone conversion, caching and rendering on the server. Prefer Python's standard library and ask before adding dependencies or changing deployment architecture.
- Serve only intended public assets over the LAN. Use verified TLS and timeouts for upstream requests.
- Add focused tests for behavior changes and mock upstream API calls in automated tests.
- Distinguish automated checks from observations on the physical device. Record the model, firmware, conditions and outcome when updating the compatibility matrix.
- Keep future features scoped to the current roadmap phase.

---
name: client-navigation-history-review
description: Verify Back, Forward, and direct links in a client-routed browser application. Use for an explicit review of browser history and rendered route state.
---

1. Pick two authorized local routes with stable rendered identifiers and a typical client-side link between them. Start in an isolated browser profile against synthetic data.
2. Open the first route directly. Follow the link and check the URL, heading or main content, and relevant navigation state. Preserve query parameters or fragments when part of the route contract.
3. Use native browser Back and Forward. Verify the URL and displayed content move together on each step. Confirm the back entry remains useful when the app supports scroll or focus restoration.
4. Open or reload the detail URL directly and check the expected content and server response. Record each action, URL, visible route identity, and failing step. Test framework state and browser behavior together.
5. Use reviewed Playwright 1.65.1 for the synthetic loopback fixture with `node scripts/probe_client_navigation_history.cjs PLAYWRIGHT_INSTALL_ROOT CHROMIUM_EXECUTABLE`. Use an authorized local server and a fresh profile with no remote navigation.

For the underlying browser contract, see the [WHATWG History interface](https://html.spec.whatwg.org/multipage/nav-history-apis.html#the-history-interface).

---
name: rtl-viewport-overflow-review
description: Verify horizontal overflow and reflow for Arabic RTL content at selected browser viewport widths. Use for a focused RTL layout audit on an authorized local page.
---

1. Select the authorized local view, representative Arabic content, and the viewport range from the layout requirements. Include the smallest supported width and widths on both sides of the affected breakpoint.
2. In an isolated browser profile, verify the document or affected container direction. Test a long unbroken title or identifier, user-generated text, and the behavior of sticky or fixed controls when relevant.
3. Measure document and affected container scroll width against client width. Use element bounds to identify a control clipped against either inline edge. Check that content is visible and usable. Hidden or clipped content can still fail with zero reported overflow.
4. Identify intentional scroll regions, such as wide data tables, with their own reachable controls. Keep those distinct from unintended page-wide overflow. Report the widths, overflowing region, and measurements. Describe Chromium viewport emulation as a browser fixture.
5. Run the synthetic fixture with `node scripts/probe_rtl_viewport_overflow.cjs PLAYWRIGHT_INSTALL_ROOT CHROMIUM_EXECUTABLE` using reviewed Playwright 1.65.1. Keep credentials, production pages, and private content outside the fixture.

Reference the [WCAG understanding document for reflow](https://www.w3.org/WAI/WCAG22/Understanding/reflow.html) for its specific applicability and criteria.

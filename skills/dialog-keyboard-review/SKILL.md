---
name: dialog-keyboard-review
description: Review modal-dialog keyboard focus, dismissal, and focus restoration in a local browser. Use for an explicit keyboard or focus audit of a dialog.
---

1. Identify the dialog opener, a stable close action, the meaningful initial focus target, and where focus should return. Use a disposable checkout and synthetic data in an isolated browser profile.
2. Activate the opener with Enter or Space. Verify that the named modal opens and focus lands on the meaningful target. Test Tab and Shift+Tab through the available controls, including wraparound. Confirm the background is unreachable by keyboard while the dialog is active.
3. Press Escape, verify the dialog closes, and observe focus on the opener or the documented replacement when the opener no longer exists. Repeat with the visible close control. Use a representative language and text direction.
4. Record the browser version, viewport, ordered focus targets, and failed step. Automated accessibility scans complement this test, which needs actual keyboard events. Report screen-reader and device coverage separately.
5. For the synthetic Chromium check, use the reviewed Playwright 1.65.1 installation and run `node scripts/probe_dialog_keyboard.cjs PLAYWRIGHT_INSTALL_ROOT CHROMIUM_EXECUTABLE`. Scope navigation to an authorized local app or fixture, with no account or private profile.

The interaction pattern follows the [W3C ARIA APG dialog pattern](https://www.w3.org/WAI/ARIA/apg/patterns/dialog-modal/).

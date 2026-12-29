# Visual design reference: UI Moments

**Status:** reference only; no dependency, runtime integration, or production release is provided by this document.

## Provenance and license

- Upstream: [guanmo-ai/ui-moments](https://github.com/guanmo-ai/ui-moments), pinned revision [a82d4693aa965034e676f0abf3bd4fcbdac8243c](https://github.com/guanmo-ai/ui-moments/tree/a82d4693aa965034e676f0abf3bd4fcbdac8243c).
- [Gallery](https://guanmo-ai.github.io/ui-moments/) and [pinned README](https://github.com/guanmo-ai/ui-moments/blob/a82d4693aa965034e676f0abf3bd4fcbdac8243c/README.md).
- Original controls, loaders, site and integration examples: Copyright (c) 2026 guanmo-ai, [MIT license](https://github.com/guanmo-ai/ui-moments/blob/a82d4693aa965034e676f0abf3bd4fcbdac8243c/LICENSE). Preserve the full applicable copyright and permission notice in copies or substantial portions.
- [Credits and separate licenses](https://github.com/guanmo-ai/ui-moments/blob/a82d4693aa965034e676f0abf3bd4fcbdac8243c/CREDITS.md): Fluent UI React, Astryx and its dependencies, Geist and Geist Mono, and other third-party materials are excluded from this reference's reuse scope. Their own licenses and notices apply; do not relabel them as UI Moments MIT code.
- Upstream reports 144 featured works and 181 additional examples. The pinned source tree contains 148 tracked files. This reference neither vendors the gallery nor redistributes third-party content.

## Original visual patterns for future design reviews

| Visual role | Examples | Design consideration |
| --- | --- | --- |
| Progress and loading | Tide Ring, Paper Fold, Article Skeleton, Level Bars | Indicate actual loading state; keep layout stable and stop on completion. |
| Navigation and feedback | Leaf Tabs, Tide Progress, Download Ring, Copy Button | Preserve readable labels and focus visibility; feedback follows actual user actions. |
| Interaction studies | Ink Switch, Detent Dial, Jelly Cube | Original standalone patterns for separate design evaluation, not a required UI dependency. |

Examples above are references to upstream work, not code included in this repository.

## Visual acceptance checklist

- Preserve each application's existing brand, Arabic RTL and English LTR layout, typography, accessible contrast, and keyboard navigation.
- Test light/dark appearance, touch targets, responsive layouts, and mobile keyboard behavior; avoid scroll jumps and layout shifts.
- Prefer short, comprehensible motion; support reduced-motion preferences without hiding information.
- Loading, completion and error feedback should reflect the actual application state; avoid arbitrary delays or decorative status claims.
- Review the exact visual change and applicable license separately before any product integration.

This document is informational design guidance only. It does not modify F1/F2 architecture, agents, instructions, tools, runtime, configuration, workflows, settings, policies, permissions, or release controls. No operational integration or deployment is claimed.

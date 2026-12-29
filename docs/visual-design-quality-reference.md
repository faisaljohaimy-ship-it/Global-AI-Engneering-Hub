# Visual design quality reference

Status: informational design reference only. This document introduces no upstream source code, executable checks, agent extensions, skills, hooks, integrations, dependencies, or production release.

## Public references and attribution

| Source | Pinned revision and attribution | Visual subject |
| --- | --- | --- |
| [Emil Kowalski](https://github.com/emilkowalski/skills/tree/3ee2f065beba5b627beba0217d79d17b9c2a8423) | [MIT](https://github.com/emilkowalski/skills/blob/3ee2f065beba5b627beba0217d79d17b9c2a8423/LICENSE), Copyright (c) 2026 Emil Kowalski | Restrained interaction motion and component craftsmanship; [public animation article](https://emilkowal.ski/ui/7-practical-animation-tips). |
| [Impeccable](https://github.com/pbakaus/impeccable/tree/627cccb231eb9d83bd38ef8bcdbbae0fca7d3048) | [Apache-2.0](https://github.com/pbakaus/impeccable/blob/627cccb231eb9d83bd38ef8bcdbbae0fca7d3048/LICENSE), Copyright 2025 Paul Bakaus | Typography, visual hierarchy, layout and design refinement. |
| [Taste Skill](https://github.com/Leonxlnx/taste-skill/tree/033b4aa63209158a6a8dd90c8a20bc2e782efbca) | [MIT](https://github.com/Leonxlnx/taste-skill/blob/033b4aa63209158a6a8dd90c8a20bc2e782efbca/LICENSE), Copyright (c) 2026 Leonxlnx | Purposeful art direction, readable content and task-centered dashboards. |
| [UI Moments](visual-design-reference.md) | Existing pinned reference, provenance and license boundaries | Original loading and feedback patterns. |
| Figma public help | [Prototype animations](https://help.figma.com/hc/en-us/articles/360040522373-Prototype-animations), [interactive component fundamentals](https://help.figma.com/hc/en-us/articles/39747190144023-Components-collection-Interactive-components-fundamentals) | Consistent component states and prototype transition concepts. |

Links identify original sources, not dependencies or endorsements. No source code, templates, executable assets, private files, paid course material, fonts, photos, icons, sponsor marks or other third-party content are included. Any future reuse requires separate rights verification and preservation of applicable notices and license terms; the repository's main license does not automatically cover separately attributed third-party materials.

## Product-specific visual quality

- **AMAN:** preserve its established emerald and water-glass identity; keep interaction and content hierarchy clear instead of adding decorative layers.
- **Fire Reports Agent:** preserve electric-blue/copper glass styling while keeping operational information and verified report values visually dominant. Maintain authorized branding, clear report labels and practical reading order.
- **Typography and layout:** use correctly licensed Arabic fonts, appropriate weights and native RTL/LTR flow. Keep headings distinct, numerical columns aligned, inputs near the content they affect and spacing consistent. Use one meaningful visual focal point rather than stacked decorative cards.
- **Motion:** use quiet, brief, interruptible transitions and a static reduced-motion equivalent. Opening menus may move from their trigger; feedback on actions should be immediate. Longer decorative animations should never delay tasks or conceal information.
- **Truthful states:** loading, progress, errors, success and verification labels reflect actual application state. Decorative feedback is not evidence of readiness, completion or operational authority.

## Visual acceptance evidence

| Area | Expected observation |
| --- | --- |
| Contrast and focus | WCAG AA: normal text at least 4.5:1, large text at least 3:1, relevant UI component boundaries/graphics at least 3:1; visible focus and meaning not conveyed by color alone. |
| Arabic and English | Correct RTL/LTR direction, readable Arabic shaping, intact labels and numerical values in both themes. |
| Mobile | Portrait and landscape, especially real iPhone/Safari: content remains within the viewport, long text wraps, table contents remain legible, composer remains usable above the software keyboard, and scrolling does not jump while typing or receiving text. |
| Motion accessibility | Reduced-motion enabled/disabled; all content remains available, transitions feel responsive, and repeated actions do not restart or destabilize layout. |
| State and report integrity | Loading, empty, error and completed states are distinguishable; generated report previews indicate the correct source and status without changing the underlying data. |

This reference describes visual quality criteria only. It neither changes F1/F2 architecture, agents, skills, settings, policies, permissions, tools, workflows, runtime or release controls nor establishes any deployed implementation.

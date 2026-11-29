# Global discovery — 2026-11-29

Metadata review only. 4 newly cataloged candidates and 6 new motion specifications. No installation, execution, external account connection, paid service, or production change. All new tools remain discovered with review fields pending. Motion entries remain specification / runtime_verified=false.

## New candidates
| Candidate | Observed release (not a pin) | Preliminary license | Compute, cost and review gate |
|---|---|---|---|
| [Cosign](https://github.com/sigstore/cosign) | [3.1.6, 2026-11-25](https://github.com/sigstore/cosign/releases) | Apache-2.0 | CLI, CPU; verify trusted issuer, signer identity, digest and bundle before accepting artifacts. Public transparency logging can disclose signing identity and metadata; do not log private artifacts without a privacy review. Registry, CI and network costs are separate. |
| [PGlite](https://github.com/electric-sql/pglite) | [0.6.0, 2026-11-23](https://github.com/electric-sql/pglite/releases) | Apache-2.0 or PostgreSQL License; PostgreSQL modifications under PostgreSQL License | Browser WASM or supported JS runtime; single-user/connection limitation. Test memory, persistent storage, offline sync conflicts and client-side data protection. Not a multi-tenant server DB replacement. |
| [OpenVINO](https://github.com/openvinotoolkit/openvino) | [2026.4.1, 2026-10-01](https://github.com/openvinotoolkit/openvino/releases) | Apache-2.0 | Supported CPU/GPU/NPU; actual requirements depend on model and device. Model weights have separate licenses; verify provenance, hashes and memory before use. No guarantee of free compute. [Supported devices](https://docs.openvino.ai/2026/documentation/compatibility-and-support/supported-devices.html). |
| [dotLottie Web](https://github.com/LottieFiles/dotlottie-web) | [web 0.83.2, 2026-11-12; React 0.22.3, 2026-11-18](https://github.com/LottieFiles/dotlottie-web/releases) | MIT | WASM/JS browser player; test memory and mobile frame budget. Animation assets and hosted/editor services have separate rights and possible fees; do not assume all LottieFiles assets are free. |

License observations are based on upstream repository disclosures and are not commercial approvals. Signed upstream release metadata is not verification of downloaded binaries. Pin reviewed revisions and verify dependency advisories, integrity, transitive licenses and SBOM before adoption. [Cosign verification guidance](https://docs.sigstore.dev/cosign/verifying/verify/).

## Motion specifications
- [Remotion](https://www.remotion.dev/docs/transitioning): cut-centered light leak without timeline shortening, dreamy flash zoom, directional multisample blur.
- [Three.js animation system](https://threejs.org/manual/pages/animation-system.html): skeletal clip crossfade with time warp.
- [Rive](https://rive.app/game-ui): live data-bound vector motion.
- [dotLottie release notes](https://github.com/LottieFiles/dotlottie-web/releases): reload-safe animated theme swap.

The [six structured discovery records](2026-11-29-motion-discovery-candidates.json) remain available for review outside the pinned motion catalog.

Treat these as design candidates, not newly invented global effects. Require reduced-motion alternatives, flash safety, deterministic rendering, Safari/Chromium compatibility and measured performance. Remotion is source-available, not OSI open source; [current terms](https://www.remotion.dev/docs/terms) and [license FAQ](https://www.remotion.dev/docs/license/faq) describe free eligibility (individuals and teams of at most three, among other categories) and specific written-permission requirements for government/public-sector bodies under the nonprofit route. Recheck entity and use-case eligibility before institutional delivery.

## Evidence
- Registry commit: e7026b2c9c136abf149edf686e2ff7cf874ad662 — 129 to 133 entries.
- Motion catalog commit: df312e1367820324f20dea2686d02dbafce96d04 — 156 to 162 entries. This records the historical write before the six candidates were moved to discovery-only evidence.
- Both writes used the fetched blob SHA; subsequent read-back matched written content and returned blob SHA, and IDs were unique case-insensitively.
- integrations/PROGRAMS.json inspected; 22 entries, GitHub marked available in existing evidence, other 21 candidates; unchanged.
- Additional cost incurred by this discovery: none. No claim of a complete security audit or runtime verification.

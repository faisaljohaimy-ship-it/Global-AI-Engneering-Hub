# Security policy

Use least privilege and project-isolated credentials, data and deployments. Keep
secrets out of Git, public logs, screenshots and this public hub. Private project
inventories and task/release state belong outside the repository in restricted
storage. The hub is development tooling, never a shared production credential or
runtime authority.

Report suspected vulnerabilities privately through the repository's configured
security-reporting channel when available; do not post credentials or customer
data in public issues. Capture affected immutable revisions, a minimal synthetic
reproducer and observed impact. Do not scan unrelated systems. Never claim RLS,
identity, compliance or production isolation based on a mocked/fixture test.

Required review surfaces: scoped source/permission diff, exact dependency lock,
upstream/license review, secret scan, unit/negative/integration/browser evidence,
performance bounds, exact release identity and rollback. No new tool, model,
provider, webhook or schedule is approved merely by being discoverable.

Continuous discovery is bounded and read-only; it records public metadata as
candidates. API/rate-limit failures stop the batch. Installation and activation
need a separate reviewed PR and verified cost/privacy/permission prerequisites.


## F1 L01: Session access policy

- Start each configured Codex or Claude Code session with no assumed access. Before the first privileged action, verify the approved provider identity, repository, environment and action. A route, task lease or repository instruction does not grant access.
- Use official provider authorization scoped to the required repository or resource. Keep personal and employer identities separate. Do not broaden permissions to work around a failed check.
- Keep G-S on its assigned branch and write paths. Enforce G-V's read-only access at the host or provider. If the host cannot enforce the separation, do not start the role; report the blocker.
- Never ask for, store or forward passwords, sign-in codes or recovery codes. Use provider-managed secrets only as needed, preferably with short-lived credentials. Keep secret values out of prompts, Git (including private repositories), handoffs and logs. A hidden UI or watermark is not an access control.
- Stop on missing, expired or mismatched authorization. Ask the owner to reconnect using the official flow. Do not switch identities, bypass signed commits or override branch protections.
- Record the engine, scope and allow/deny outcome without secrets. Before claiming enforcement, verify a permitted read and a denied off-scope write on disposable resources in each configured host. A successful test in one engine is not evidence for the other.

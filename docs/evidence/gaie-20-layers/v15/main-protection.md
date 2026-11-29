# Protect main and keep reviews independent

GitHub reports `main` at `8f67de2639113f2f7f56d9f6976aaf48590743f9` with branch protection disabled, zero effective rules and no repository rulesets. The administrator-only classic protection detail returned HTTP 403. The collaborator inventory shows one accepted collaborator and zero write-capable accounts distinct from the owner. [Repository rules](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/settings/rules) · [Protection metadata](https://api.github.com/repos/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/branches/main)

## V15 ruleset attempt

After the owner authorized configuration, the connector attempted to create
the exact main-only baseline ruleset. GitHub returned HTTP 403, `Resource
not accessible by integration`. A fresh read confirmed zero rulesets, zero
effective main rules, and `protected:false`. Creating repository rulesets
requires `Administration: write` on the connection.
[Proposed request body](main-protection-ruleset.json) ·
[GitHub API permissions](https://docs.github.com/en/rest/repos/rules#create-a-repository-ruleset)

The proposed baseline blocks force pushes and deletes, requires up-to-date
pull requests and the eleven exact check contexts, retains merge commits,
and has no bypass actor. Repository review approval remains manual while
there is no eligible independent reviewer. After the reviewer accepts, the
owner can require one formal approval and approval of the latest push.
CODEOWNERS enforcement follows the separate trusted-source update.

## Owner actions

1. Apply the main-only baseline from the repository's Rulesets settings.
   The optional API route uses owner-controlled credentials restricted to
   this repository with `Administration: write`, kept in the owner's own
   environment. The API denied that permission to the current integration.
   Use the exact checked contexts and source app from the proposed body.
   [Rulesets settings](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/settings/rules) ·
   [Proposed body](main-protection-ruleset.json) ·
   [Fine-grained credential permissions](https://docs.github.com/en/rest/repos/rules#create-a-repository-ruleset)
2. Invite one qualified independent reviewer with the minimum Write role.
   After acceptance, verify the reviewer is separate from the creator and
   last pusher. Set one required fresh approval and approval of the latest
   push. CODEOWNERS enforcement follows only once a separately approved
   policy covers the checker dependencies and a distinct code owner.
   [Collaborator settings](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/settings/access)
3. Record the owner disposition on #44 from the owner account, citing
   the exact head `2627ed1`, reviewed scope, expiry and revocation. The
   distinct reviewer then submits a GitHub approval on that head. The
   proposal needs a separate approved enforcement change before any
   change to the current Context7 assignment.
   [Current draft #44](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/pull/44)

## Set up an eligible independent reviewer first

1. In **Settings → Collaborators**, the owner selects and approves an independent security-qualified reviewer. Grant the minimum repository role eligible for required reviews, **Write**, and wait for acceptance. Confirm the reviewer remains separate from the PR author and last pusher. The only verified account today is the owner, who authored both #43 and #44. If a reviewer produces or pushes the revised change, use another eligible independent reviewer or assign the revision to its producer for a fresh independent review. [GitHub required reviews](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches#require-pull-request-reviews-before-merging)
2. While the repository has no eligible independent reviewer, retain the manual gate. After acceptance, create an **Active** branch ruleset targeting only `main`. Require a pull request, one independent approval, dismissal of stale approvals, approval of the most recent reviewable push and resolution of conversations. Block force pushes and deletions. Keep the bypass list empty. Preserve merge commits, as required by the release checklist. [GitHub ruleset options](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets) · [Release checklist](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/blob/8f67de2639113f2f7f56d9f6976aaf48590743f9/docs/specs/gaie-20-layers/RELEASE_CHECKLIST.md)
3. Make the already-established PR workflow checks required, require the branch to be up to date and set the expected source app where the rules UI supports it. Check the job name and workflow identity for each context on the final head and current merge base. The existing ownership job reads the checker from the exact base. Maintain a separate authenticated review of its workflow source and executable dependencies until a trusted-source enforcement mechanism is configured and demonstrated. [Current ownership workflow](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/blob/8f67de2639113f2f7f56d9f6976aaf48590743f9/.github/workflows/component-ownership.yml) · [Observed PR contexts](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/commit/142f3788ad3ee6d1334d7f0a2df9167321da9396/checks)
4. Through the existing authorized governance process, have a separate reviewed change add an independent eligible Code Owner for the ownership workflow, policy, checker, CODEOWNERS and the checker’s executable SDK dependency. Verify that the approved change also adds that dependency to the existing path protection and exact-base checks. Enable **Require review from Code Owners** only after GitHub recognizes at least one eligible independent Code Owner for those paths. Keep protections compatible with the rule against reviewing one’s own work. [Current CODEOWNERS](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/blob/8f67de2639113f2f7f56d9f6976aaf48590743f9/.github/CODEOWNERS) · [GitHub Code Owners requirements](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners)
5. Verify the resulting rules on `main`. Record the rule ID, effective status contexts and app source, the authorized reviewer count and an approval by a separate account on an eligible exact-head PR before relying on automatic enforcement.

## Treat PR #44 as an inactive proposal

The draft is synchronized at `2627ed15f3f54a9ec1ec27ad4adc80d7dc13c95d` on verified `main`. Its scope stays the two original proposal documents. GitHub reported zero formal reviews and zero requested reviewers at synchronization. The old draft's two broad failures came from its prior receiving base. All eleven new exact-CI checks passed. The proposal remains a draft with zero formal GitHub approvals.

The owner records an authenticated disposition on the exact proposal and names its independent reviewer. The reviewer submits an independent GitHub review after inspecting the current base, the proposal scope, expiry, revocation and six completion gates. A separate approved trusted-base change is required for any active temporary assignment. Context7 remains `LOCKED`. The original Claude Code declaration requirement remains in force unless the owner independently approves a policy amendment for it. [Draft proposal](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/pull/44) · [Active policy](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/blob/8f67de2639113f2f7f56d9f6976aaf48590743f9/governance/policies/component-ownership.json)

The independently inspected CI-sync candidate is `2627ed15f3f54a9ec1ec27ad4adc80d7dc13c95d`, tree `a7d6ff52fc9f9c8dae0a3ca881180a7725a59b8b`. It adds the same two byte-identical proposal documents to current `main`. The scope of this review is CI synchronization. The proposal remains inactive and its approval fields remain empty.

## Existing PR check contexts

The latest integration PR head recorded these successful contexts from the `github-actions` app (integration ID `15368`). Verify the workflow identity behind each context and revalidate the exact current subject before requiring it.

- Verify runs `test` and `motion in Chromium`.
- Operating System runs `operating system and motion unit tests` and `fresh Chromium and Motion Studio runtime evidence`.
- Security and Dependency Audit run `Tracked secrets and Python execution hazards` and `Audit exact tracked npm locks`.
- Motion Cross-Browser runs `Motion Studio in firefox` and `Motion Studio in webkit`.
- Next-Gen Intelligence runs `Original camera motions in Chromium`.
- Governor isolation runs `Full sandbox tier with no skipped isolation test`.
- Component ownership runs `Check exclusive component ownership`.

[Exact integration checks](https://github.com/faisaljohaimy-ship-it/Global-AI-Engneering-Hub/commit/142f3788ad3ee6d1334d7f0a2df9167321da9396/checks)

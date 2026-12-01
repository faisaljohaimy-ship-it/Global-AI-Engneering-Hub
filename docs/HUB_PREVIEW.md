# Public Hub browser preview

The Hub already includes two browser applications: Motion Studio and Motion Lab.
Their preview is separate from every product deployment. It does not activate
OpenRouter or other providers; the corresponding backend checks remain required.

## Dedicated target

| Field | Value |
| --- | --- |
| Repository | `faisaljohaimy-ship-it/Global-AI-Engneering-Hub` |
| Vercel team | `team_lFSyX3zRr4VzdY5egj5xO2Ro` |
| Project | `gaie-hub-preview` |
| Project ID | `prj_Ql6P8bdAof9AzxJ7Xt8PUQRpukit` |

The project identity was returned by creation on 2026-12-01. Creation requested
the repository above, framework `null` (Other), repository root (`rootDirectory:
null`), an empty install command, build command
`node scripts/build_hub_preview.mjs`, and output directory `hub-preview-static`.
These are the supplied configuration values; the normalized project read omits
the full Git/build settings. Deployment logs and source/asset checks must verify
the resulting behavior. SSO was returned enabled for `all_except_custom_domains`.
This document alone is not a deployment or GitHub environment success receipt.

## Static build

Run from a checkout of the exact reviewed commit:

```sh
node scripts/build_hub_preview.mjs
```

Only explicitly named public browser files are copied. The builder requires no
Git executable or `.git` directory, package installation, network, credentials,
server functions, paid add-ons, or product assets. It rejects symlink inputs,
unlisted Motion Lab dependencies, credential-shaped content, and unsafe existing
output. Local validation must check that its listed inputs are tracked at the
reviewed commit. No directory is copied wholesale.

Native paths and bytes are preserved, including `/motion-studio/index.html`,
`/motion-lab/index.html`, sibling SDK modules, motion specifications and the shader.
The generated `/index.html` is the real Studio document with one
`<base href="/motion-studio/">`, so its styles, modules and Lab links resolve at
the root URL. `_hub-preview-manifest.json` records output SHA-256 values and the
optional provider-supplied commit metadata; that metadata is not independent Git
provenance. Build in a fresh checkout or move earlier `hub-preview-static` output
before rebuilding. The builder reserves its output path exclusively.

## Exact-commit Preview gate

Deploy through this project's Git connection with the full reviewed commit SHA,
its actual pull-request branch and PR number. Use the returned project ID, never
a product project. Omit the target for a normal preview and inspect the returned
target: a new project's first deployment may be production. Do not attach custom
domains, promote a product deployment, upgrade the plan, or enable paid add-ons.

Require provider build logs proving the intended repository/ref/commit and a
READY preview, then smoke the root Studio, its module/CSS/catalog dependencies,
the linked Lab, and representative controls. Confirm a real successful GitHub
deployment in the required `Preview – gaie-hub-preview` environment on the same SHA. The native
Vercel GitHub integration can publish deployment records; a generic Vercel check,
canceled build, local receipt or manually asserted success is insufficient.
Missing environment evidence keeps the gate pending. Code analysis and all other
required checks remain separate gates. Existing product aliases and settings
must remain unchanged.

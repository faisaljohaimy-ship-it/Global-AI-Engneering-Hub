# GAIE Engineering Intake for ChatGPT

`plugins/gaie-chatgpt/` contains the skills-only Agent Plugins package
`gaie-chatgpt` v1.0.0. It turns English or Arabic requests into scoped
engineering handoffs. Its workflow runs in conversation and uses the details
provided there. The authorized local GAIE workspace performs any engineering
execution using its separate Codex installation. [Plugin architecture](https://developers.openai.com/plugins/concepts/plugins)

From the GAIE Hub root, create a ZIP using the reviewed checkout.

```sh
(
  cd plugins/gaie-chatgpt
  python3 -m zipfile -c /absolute/path/gaie-chatgpt-v1.0.0.zip plugin.json assets skills
)
```

OpenAI documents skills-only ZIP upload through the Plugins dashboard. The
authorized publisher selects its verified developer identity, uploads the ZIP,
and completes metadata and skill checks before submitting for review. Use the
dashboard's required publisher display name if it differs from the team label
in the package. Workspace distribution follows that workspace's admin
policies. [OpenAI submission process](https://developers.openai.com/plugins/deploy/submission)

The package was prepared and checked locally. Portal validation, publication,
and hosted ChatGPT installation remain unverified.

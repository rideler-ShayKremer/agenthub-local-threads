# GitHub Copilot instructions — agenthub-local-threads

Read `README.md` first for what this project is and how to run it.

## Copilot cloud agent: runtime, secrets and external services
- Sessions normally run in a GitHub cloud sandbox. `copilot-setup-steps.yml` only applies to
  sessions on GitHub Actions, so don't add one or rely on it. Install what you need with this
  repo's own commands.
- You can't read GitHub Actions secrets, and that is intentional. Never ask for a real key to be
  exposed to you as an environment variable, and never put one in code, logs, commits or PR text.
  Use placeholders, mocks or a dry-run mode, and say in the PR what you couldn't verify.
- External services are reached only through MCP servers that the owner configures in the
  repository settings. Their keys are Agents secrets named `COPILOT_MCP_*`, which only the MCP
  server can read. If you need a service that isn't connected, say so in the PR. Don't install a
  vendor CLI and look for credentials.
- When you propose an MCP server, list the exact tools it needs, read-only where possible.
  Never propose `"tools": ["*"]`.
- GitHub Actions workflows can read the repo's secrets. If you add or change one, give it the
  smallest `permissions:` that works, pass secrets only to the step that needs them, never use
  `pull_request_target`, and call the change out in the PR description.

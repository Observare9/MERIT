# Security

MERIT is an experimental desktop application. Use sample data while evaluating it. Keep the desktop on loopback and leave billable connections disabled until you understand the route.

The offline demo gives the specialist a fixed prompt. That check covers the prompt alone. A native client may have its own permissions, credentials, tools and history. [Experiment 1](docs/experiment-1.md) tracks the independent checks on process and network behavior.

## Reporting a problem

Contact the maintainer privately. Send the affected revision, steps using invented data and the result you expected. Keep real prompts, tokens, local addresses, journals and screenshots of signed-in accounts out of public issues. If a credential was exposed, revoke it with the issuer and review usage immediately.

## Before any public push

Read the full outgoing diff and its commit messages. Check the author and committer identities. Use a full clone and trusted tools. The index and history checks catch a limited set of patterns. They can miss private information.

From the repository root, run `python -B app/preflight.py --scan --trivy-cache PATH` with verified Gitleaks and Trivy binaries and an existing Trivy database. Replace PATH with the cache directory. A missing scanner or database leaves the check incomplete. The dependency check covers the optional pinned DBOS lab packages. Review other build tools and services separately.

Inspect untrusted contributions before executing code from them, including their proposed checks. See the [desktop security notes](app/SECURITY.md) for the release checklist and [assignment rules](app/ASSIGNMENTS.md) for worker scope.

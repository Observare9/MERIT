# Security

MERIT is a desktop prototype. Try it with made-up data. Keep the desktop listener on loopback and leave paid connections off while you get familiar with the app.

## What leaves the machine?

The [offline examples](docs/replay.md) work without an account. A live discussion sends the question and subsequent replies to the selected participants. A native client may also have access to its own history, credentials and tools.

In the [specialist test](docs/handoff.md), MERIT checks exactly which text it hands the specialist. That test can't tell you what else a native client can read. [Experiment 1](docs/experiment-1.md) tracks the separate Windows process and network checks.

## Report a problem privately

Tell the maintainer which revision you used, how to reproduce the problem with invented data and what you expected to see. Leave real prompts, journals, tokens, local addresses and account screenshots out of public issues. If a credential leaked, revoke it with the issuer and check recent usage immediately.

## Before publishing

Review the outgoing diff, commit messages, authors and committers. A scan can miss a private note or an unfamiliar credential format. Inspect contributions and any proposed tests before you run them.

From the root of a full clone, use verified copies of Gitleaks and Trivy. Replace `PATH` with the directory containing the Trivy database cache.

```sh
python -B app/preflight.py --scan --trivy-cache PATH
```

Gitleaks checks the history of the current commit. Trivy scans a copy of the committed files for secrets and vulnerabilities. MERIT also checks that Trivy found every pinned package in the optional DBOS lab. Review external services and build tools separately. A missing scanner or database leaves the check incomplete.

[Desktop release checklist](app/SECURITY.md) · [Worker permissions](app/ASSIGNMENTS.md) · [Threat model](app/THREAT_MODEL.md)

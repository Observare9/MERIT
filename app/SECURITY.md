# Security and private reporting

This build is experimental. Report a problem directly to the owner using a private channel. Include the version, the minimum synthetic reproduction, expected behavior and observed result. Omit tokens, screenshots of accounts, prompts, journals, provider logs and real hostnames.

## Before release

- Review staged content and the complete Git history. Run the built-in checks in ENGINEERING.md, then use dedicated secret and dependency scanners on the full clone. An absent scanner is an outstanding check. Inspect bundled third-party components and action pins separately.
- Confirm direct API calls start disabled. Set an explicit rolling 24-hour limit and per-call reservation in desktop settings before enabling. A reservation estimates exposure. Provider billing, tool use and delegated agents can differ. Set independent provider limits and alerts.
- Verify session handling, origin checks, room membership, participant scope, escaped rendering and refusal paths after any endpoint change. Keep the desktop service on loopback. Test phone access separately under PHONE.md.
- Back up before changes. Verify an encrypted off-device restore, local file permissions and rollback on the target machine. Check that logs, receipts and screenshots sent outside the machine contain only approved data.
- If a real credential leaks, disable the connection, revoke or rotate the credential with the issuer, inspect usage and relevant logs, then review exposure in history, clones and artifacts. Removing a file does not revoke a key.

## Release blockers

Stop on unverified receipts, stale authorization, unexplained charges, a failed recovery comparison, missing production evidence or a secret finding. Do not automatically retry a request with unknown completion. No hosted deployment or public reporting endpoint is configured by these instructions.

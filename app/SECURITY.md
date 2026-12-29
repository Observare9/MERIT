# Desktop release checklist

If you found a problem, [report it privately](../SECURITY.md). Keep real prompts, journals, provider logs, hostnames and account screenshots out of the report. Use invented inputs to show what happened.

## Before shipping a build

- **Source.** Inspect the staged files and the entire outgoing history. Run [the local checks](ENGINEERING.md) and both [dedicated scans](../SECURITY.md) on a full clone. Check bundled dependencies and pinned actions separately. Record anything you couldn't check.
- **Costs.** Verify that direct API calls start disabled. Before enabling one, set a rolling 24-hour limit and a reservation per call. Configure limits and alerts with the provider too. An estimate can miss tool use or work delegated to another agent.
- **Access.** After changing an endpoint, test the session, origin, room membership, participant permissions, output escaping and rejected requests. Keep the desktop listener on loopback. Check [phone access](PHONE.md) separately.
- **Recovery.** Back up before changing the installation. Restore an encrypted copy from another device. On the target machine check file permissions and rehearse rollback. Inspect logs, receipts and screenshots for private data before sharing.

## When to stop

Hold the release if you find a secret, a stale approval, an unverified receipt, an unexplained charge, a failed restore comparison or missing evidence for a production claim. If a request might already have reached a provider, check its status before you retry.

If a credential leaks, disable the connection and revoke or rotate the credential with its issuer. Check usage and logs, then trace where it appeared in history, clones and build artifacts. Deleting the file leaves the credential active.

These steps set up neither hosting nor a public reporting endpoint.

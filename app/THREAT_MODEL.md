# MERIT preview threat model

The owner controls the desktop. The journal, backups, exports and local model context are private. External models, imported text, sensor deliveries and retrieved documents cross independent trust boundaries.

| Failure | Control to exercise | Residual risk |
| --- | --- | --- |
| Wrong participant receives history | Check membership, receipt, message boundaries and current revision in test_rooms and test_workspace | A user can deliberately copy a prompt containing another person's words |
| Untrusted reply requests action | Scope review packets, render text, require fresh approval and keep votes advisory in test_council | Native tools, remote hooks and third-party retention remain external |
| Duplicate send after interruption | Reserve a single slot, preserve uncertain states, exercise test_review_recovery | A provider can finish without a local receipt |
| Budget race | Reserve before dispatch under the send transaction in test_budget | Pricing and agent tool costs may differ from estimates |
| Corrupt restore looks valid | Verify database references and reconstruct the original review packets with operations.check_copy | An attacker who can rewrite the whole local database could also replace checksums |
| Conflicting telemetry | Authenticate the channel upstream, deduplicate identity, retain bounded alternate readings and review locally | Receiver tests simulate identity. Rate control and transport authentication remain external |
| Private data reaches Git | Review named paths, staged blobs, change history and allowlisted archive | Pattern scans miss novel secrets, private prose and third-party retention |
| Stale or misleading dashboard | Show all attempts, incomplete coverage, quarantine and global skipped delivery warnings | A local snapshot can be stale or incomplete |

The offline lab cannot prove broker delivery. Physical compromise, privileged malware, a malicious provider and an already compromised operating system are outside this preview's defenses. Before offering a hosted product, separately review tenant separation, identity, uploads, network exposure, billing, deletion, accessibility and incident response.

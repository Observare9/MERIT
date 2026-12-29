---
name: threat-model
description: Trace sensitive data across trust boundaries and assess which protections need evidence.
---
# Defensive threat model

Use approved design documents or synthetic examples. Do not request secrets, probe live systems or change permissions.

1. Identify the asset, its owner and the intended recipients. Trace one request through storage, processing, logs, exports and deletion. Mark where the acting identity or trust level changes.
2. For each boundary, compare intended access with documented controls. Consider a stale session, a revoked participant, an unintended recipient and an unavailable dependency.
3. Prioritize the highest-impact gap. Specify a narrowly scoped protection, an isolated regression check and what exposure remains after it passes.

## Acceptance checks

- Each material data flow has an owner, a destination and a purpose.
- An authorized case succeeds and a denied case stays private in the proposed check.
- Each control is labeled as observed, proposed or unverified, with the evidence needed.

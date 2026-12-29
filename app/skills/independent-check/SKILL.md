---
name: independent-check
description: Independently verify a claim, proposed fix or decision against requirements and evidence.
---
# Independent verification

Start from the requirement, immutable inputs and primary evidence. Form an assessment before reading an earlier verdict when possible. Disclose any prior conclusions you already saw.

1. Define what would prove or refute the claim. Pin the revision, fixture and expected behavior.
2. Compare the observed result with the requirement. Check one boundary case and one failure path. For a diff, look for a test that fails on the old behavior. Use only authorized read-only evidence or isolated fixtures.
3. Record the strongest counterexample. Classify each material claim as supported, contradicted or unknown. Missing visibility, a failed query or an unavailable artifact cannot prove that nothing happened.
4. Give the smallest follow-up that would resolve uncertainty. State whether the evidence is sufficient to proceed. Leave approval to the owner.

## Acceptance checks

- Reference the original requirement and actual evidence.
- Include a counterexample or uncertainty with its consequence.
- Separate verified behavior from untested assumptions.

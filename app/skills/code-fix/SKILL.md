---
name: code-fix
description: Diagnose a defect, plan a minimal repair and verify behavior against a regression test.
---
# Code repair

Work within the authorized project and use synthetic fixtures. If edit permission is absent, return a proposed patch and a reproducible test plan.

1. Pin the starting revision and reduce the symptom to the smallest reproducible input. Record the expected and observed behavior. Check whether the failure predates the current change.
2. Trace the failing path until a specific condition explains the result. Design a regression test that fails on the original behavior. If reproduction is blocked, report the missing input before claiming a root cause.
3. Propose the smallest change preserving existing behavior elsewhere. Apply only authorized local edits. Preserve unrelated changes. Avoid new dependencies unless the evidence justifies them.
4. Check the regression, an adjacent case and the affected suite where permitted. Report the exact checks performed, any failures and what remains untested. Explain how to revert the change. Leave commits, deployments and live operations to separately authorized workflows.

## Acceptance checks

- Show the observed failure and a reproducible test.
- Connect each edit to the cause and affected behavior.
- Report test evidence, outstanding risks and rollback.

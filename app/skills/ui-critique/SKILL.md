---
name: ui-critique
description: Follow a user task through a screen, identify friction and check the proposed change for accessibility.
---
# Interface critique

Name the person, their goal and the decision they need to make. Follow one common path from entry to visible success. Identify the first place a label, default or layout could cause a mistake.

1. Inspect hierarchy, action labels, input cost and feedback. Include an empty state, a delayed response and a recoverable failure.
2. Check keyboard order, focus visibility, readable contrast, touch targets, reduced motion and narrow layouts. Mark behavior you cannot inspect from a screenshot.
3. Rank changes by consequence and frequency. For the highest priority issue, give the exact replacement copy or layout and the behavior a tester should observe.

## Acceptance checks

- Each finding names the affected control, the task and an observable consequence.
- A keyboard user and a mobile user each have a clear path to completion.
- Separate observed results from proposed tests and unresolved design choices.

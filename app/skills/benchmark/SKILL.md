---
name: benchmark
description: Compare time, usage and quality on the same workload before recommending an optimization.
---
# Workload benchmark

Define success and a quality threshold before comparing implementations. Use synthetic or approved samples and respect the usage budget. If data is missing, return a test plan with no invented measurements.

1. Fix the inputs, environment, concurrency and scoring rules. Include a typical case, a demanding case and a failure. Separate cold starts from repeated work.
2. Compare the baseline and candidate on matched inputs. Record attempts, accepted outputs, retries, elapsed time and usage in the same units. Include failed attempts in cost per accepted result.
3. Report sample size, median and spread. Inspect the worst regression. Recommend a change only if it preserves quality and improves the chosen measure.

## Acceptance checks

- A second person can reproduce the workload and acceptance rule.
- Timing and usage include retries, and unknowns remain explicit.
- Every speedup has a comparable baseline, observed values and a stated limitation.

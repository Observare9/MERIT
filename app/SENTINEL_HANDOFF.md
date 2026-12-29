# Review a Sentinel snapshot before sharing it with Hermes

The command below prints a draft for you to copy. It runs locally without opening the journal, writing a file, contacting the Pi or sending anything to Hermes. It leaves alarms alone.

## Try a simulated USB outage

Run each command separately from `app/`.

```powershell
python -B -m sentinel.handoff --demo
```

Read the preview. The demo should report an outage with `usb_disconnected`. Verify that the summary describes only what you intend to share. If it does, replace `REVIEW_ID` below with the full local review ID.

```powershell
python -B -m sentinel.handoff --demo --approve REVIEW_ID
```

Preview goes to standard error. Standard output stays empty until the ID matches. Keep the streams separate. A mismatched ID or rejected input exits with code 2. Nothing is sent in either step.

## Review an offline export

Use one fixed, sanitized JSONL export for one node. Read the schema in [ENGINEERING.md](ENGINEERING.md). Supply the UTC evaluation time in seconds for that snapshot. The following example uses PowerShell with a local ASCII export and an illustrative time. Replace both for your snapshot.

```powershell
Get-Content -LiteralPath .\samples.jsonl | python -B -m sentinel.handoff --stdin --now 1700000180
```

For configured limits, add `--temperature-f LOW HIGH` or `--humidity-pct LOW HIGH` with your own numeric ranges. Repeat the same command with `--approve REVIEW_ID` after inspecting the preview. The ID covers the bytes received on standard input, the evaluation time, the configured ranges and the proposed text. Changes require a new review even when the visible categories match. The ID is a local consistency check. It does not authenticate the source, expire, or prevent repeated copies.

Only the final state, issue categories, names of configured limits, active threshold alarms and whether they are held appear in the message. Missing data can leave a prior alarm unresolved. A healthy result with no limits configured describes the data feed only. No sensor values, thresholds, timestamps or device identifiers are included.

Before copying, verify the intended Hermes destination, permissions, retention and provider budget as described in [HERMES.md](HERMES.md). Share only the approved message. Keep raw data and the local review ID private. Hermes may retain messages or use tools despite a request for text only. Treat replies as suggestions for human review.

Run `python -B -m unittest -q test_sentinel_handoff test_telemetry test_hermes_link test_integration` for the local checks.

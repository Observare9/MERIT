# MERIT engineering guide

Run the commands on this page from `app/`. Start with a clean checkout and keep working journals elsewhere. For checks that cover the whole repository, start in [Contributing](../CONTRIBUTING.md).

## Check a change to discussion routing

On a fresh checkout, build the icons first. The Python tests below cover the live discussion protocol with test replies. The JavaScript suite checks routing, native consent, follow-ups and cancellation.

```sh
python -B build_icons.py
python -B -m unittest test_live_dialogue
node test_talk.js
```

For a manual check, send a follow-up while a reply is pending. Reopen the chat. The original review should still sit with the message it reviewed, even if the follow-up finished first.

## Performance and recovery checks

`python -B perf_gate.py` exercises 24 local HTTP turns with fake inference, persists replies and verifies restored receipts. The release tests enforce p95 limits of 250 ms per turn and 125 ms per restored receipt, plus 2.5 seconds for the isolated restore. These are local engineering budgets. Browser layout, model time, network delivery to Hermes and live NATS acknowledgements remain separate measurements.

`python -B local_study.py --pairs 1` runs an optional fresh-engine and warm local echo comparison. It requires the installed local model and resources for two starts. A request to turn off thinking does not establish the runtime mode. Never use the echo result as a quality score.

`python -B bus_recovery.py SNAPSHOT_DIR --state-sha256 STATE_HASH --orchestrator-sha256 ORCH_HASH` accepts detached SQLite backups and hashes retained separately when the backups were made. Use private, local temporary storage. The test checks each restored file independently. It cannot establish a common transaction boundary or prove recovery on another host.

`python -B -m unittest test_integration_staging` uses separate local memory clients and a mocked gateway. Removing a pin does not recall a previously shared export. Revoke access to that export separately.

## Build and test locally

Use Python 3.14 and Node 24 for this preview. In VS Code open the project folder and select **Terminal → Run Task**. Tasks use the folder as their working directory. No task runs automatically when the folder opens. The initial checkout needs the first command below. Pick a new ZIP filename on every build.

```sh
python -B build_icons.py
python -B check_index.py
python -B release_checks.py --history
python -B -m unittest -q
node build_health.js --check
python -B verify_release.py MERIT-review.zip
python -B test_review_recovery.py
python -B test_integration.py
python -B soak_merit.py --seconds 240 --speed 50
```

The index check belongs in a Git checkout. The archive contains the allowlisted release, not a Git checkout. Use a full clone for the history scan. The public workflow checks pull requests and changes to main. Manual runs are also supported. Before running it, check Actions billing and the runner, action pins and TypeScript package. A local result says nothing about hosted runner status.

Use one branch per change. Review the staged diff and run the repository checks before committing. The source inventory lives at the repository root. Keep local data out of Git and test rollback in a separate directory.

## Preview exercises

### Keeping the desktop model menu across upgrades

Choose **Settings → Connections → Remember models** and check the names before saving. On Windows the desktop launcher reads `%LOCALAPPDATA%\MERIT\model-menu-v1.json` independently of the install folder. A new desktop build can use that list with a fresh journal. Only Claude Code and Gemini model names are stored there. ChatGPT retains its own registration. No prompts, keys, account credentials, per-chat permissions or billing settings are copied. The standalone key wizard and phone companion do not load this preference.

Claude Code's default and latest aliases can route to different releases over time. Select an exact version for repeatability. An explicit `MERIT_CLAUDE_MODEL` setting takes priority. For Antigravity, **Load Gemini versions** refreshes a remembered catalog. A cached name does not prove present access. A native send still requires approval. **Disable** applies to this session. **Forget saved models** clears the shared list for future launches, leaving local history and the standard Claude choices intact.

### Testing connected models

In a fresh desktop window choose **Settings → Test models**. Review the selections and test message. Each selected route gets a separate random code through the regular chat path. Tests consume subscription allowance and can load a local model. Paid API routes and Harness Link are excluded. Native agents require approval and may keep history. The test does not include journal context or attachments. Each run creates one local chat. Only the synthetic prompts and provider replies from this run enter that chat.

The panel runs one request per provider family at a time with three families at most. Close the panel to keep working. **Stop queued tests** leaves in-flight requests alone. A lost acknowledgement triggers a receipt lookup only. If you quit, reload or lose the connection, inspect **Last results** before starting a new check. This read-only view covers attempted requests that reached the journal. Queued choices and pre-dispatch errors may have no journal entry. The latest run remains available in the current window until a reload. Use **New test** to review another selection.

The live check matches the reply and receipt to the run, request, provider, sequence and expected code. The historical view cross-checks the saved prompt, route, model receipt and response. It does not authenticate a database against someone able to rewrite it. A correct reply is a connectivity check. A provider-reported name is separate evidence. An alias can change destinations, and a different reported version on a pinned route is flagged. Check sign-in and availability before using an old result to choose a model.

**Connections** controls the current session. Use **Connect-Models.pyw** to disconnect a ChatGPT account or configure optional metered routes. **Team options** controls roles, review depth and context. Review each recipient and the shared text before sending.

### Local checks

- Run `python -B provider_check.py` for local launcher discovery. No account, pricing, permission or model access is established by finding a launcher. Try `python -B provider_check.py hermes --outcome uncertain` for the manual recovery guidance.
- Run `python -B workspaces.py status` in the checkout. From a clean branch use `python -B workspaces.py add sensor-review` for an independent task. Assign one owner, review the diff and integrate after checking tests. Worktrees share Git history and user permissions.
- Run `python -B preflight.py` to check committed source, workflow pins and available scanners. Missing coverage returns a nonzero result. With reviewed local scanners and a current offline Trivy database, use `python -B preflight.py --scan --trivy-cache PATH`. A pattern filter alone cannot establish that source is safe.
- Run `python -B benchmark.py --samples 50 --rooms 32 --pins 6` to compare searches on temporary data. Check answer parity and SQL counts first. Compare latency on the same machine with similar load. Search returns up to twelve verified excerpts for a participant. Project scope requires matching team membership. The current conversation comes first, followed by recent eligible conversations up to 64 total. Check the incomplete-search message before assuming an excerpt is absent.
- Run `python -B evaluation.py prompt` for the sensor packet. Give each reviewer the same packet without answer keys or peer replies. Pipe one answer vector per reviewer on separate lines to `python -B evaluation.py record --out run.json`. Keep the order privately. For the twelve decision cases add `--suite decisions --seed 19` to both prompt and record. Use `python -B evaluation.py score run.json` and `python -B evaluation.py compare before.json after.json --confirm-order` after checking participant order. Keep run files outside source control. Repeated exposures measure familiarity as well as performance.
- Run `python -B -m sentinel.telemetry --demo` for synthetic data. For a prepared offline export use `python -B -m sentinel.telemetry --input samples.jsonl --now 1700000000` with the actual evaluation time. Each line has exactly six fields. For example, `{"scrape_s":1700000000,"sample_s":1699999995,"collector":true,"usb":true,"temperature_f":77.4,"humidity_pct":40.9}`. Times are UTC epoch seconds. Preserve unknown sample times as null. Never substitute the scrape time for the acquisition time. A repeated scrape cannot clear a held alarm. This command has no live Pi connection and sends no notifications.
- Run `python -B -m unittest -q test_integration test_decisions` to verify the combined synthetic recovery path and decision controls. These tests exercise application behavior on temporary data. Use separate evidence for physical failures, browser behavior, provider charges and off-device recovery.

## Offline dependency coverage

The packaged desktop uses Python's standard library, and the release builder checks import names. The optional DBOS comparison has separate, hash-pinned Python requirements in `experiments/dbos_compare.py`. Preflight reads the committed declarations without running the comparison. It writes their normalized names and exact versions to a temporary requirements file alongside the disposable source copy. The original hashes still govern the comparison.

Trivy must scan the source tree with vulnerability and secret checks and return the matching pip package inventory for that file. Missing, unrelated or partial results prevent a pass. This inventory covers declared optional lab packages only. Review the external model clients, Python runtime, CI tools, action revisions, native libraries and wheel provenance separately. No packages are installed during this check.

## Local performance and integration checks

Run `python -B local_probe.py qwen3.5:9b --compare --pairs 5` only on a host with that model installed and available memory. The command starts a separate local engine and sends eleven synthetic echoes. It measures the first request separately, then alternates the order of the two settings. It leaves chat preferences and the journal alone. Compare elapsed time, load, prompt processing and generation separately. The first request includes startup and may benefit from operating system caches.

The report verifies the echo and records the requested setting. A missing thinking field cannot establish the effective setting. Treat the comparison as exploratory until the runtime confirms the mode independently. Use paired cold and warm controls before considering a default change. Do not infer chat quality or speed from an echo.

See [the Sentinel handoff](SENTINEL_HANDOFF.md) for an offline review workflow. The two-reader memory test uses disposable snapshots and real local stdio processes. Replacing or removing a snapshot blocks subsequent reads. Restoring the exact bytes restores access. This does not erase copies a client has retained.

## Nine work areas

| Area | Evidence available here | Still needed |
| --- | --- | --- |
| 1. Decision review | Live desktop review and Stop, plus offline restore and process-exit drills | Phone layouts, Windows forced colors and independent owner walkthrough |
| 2. Production readiness | Index and history filters, expense reservations, local restore and review checks | Dedicated secret and dependency scans, encrypted off-device recovery, hosted CI and alerts |
| 3. Collaboration | Live three-provider review, peer critiques, votes and challenges with matching evidence | Human adjudication and termination criteria before autonomous discussion |
| 4. Memory | Exact participant excerpts, confirmed replacement, single undo, scoped search and private snapshot reader | Check each destination and deletion behavior with separate test accounts |
| 5. Performance | Python orchestration, TypeScript health interface, C++17 sensor queue, batched source reads | Profile real models, UI layout and GPU/RAM use on target hardware |
| 6. Hermes and integrations | Manual handoff and optional gateway, content-free replay and aggregate view | Authenticated staging, message-bus permissions, budget boundaries and independent integration tests |
| 7. Hardware | Reconnect, lost ACK, conflict retention, crash tests | Verify Node 01 independently, test reboot and power-loss tests, independent alert and broker evidence |
| 8. Colosseum | Six sensor and twelve decision cases with paired scores, coverage and measured-cost completeness | Freeze a larger held-out set, run consented models and repeat with blind human scoring |
| 9. Delivery | Staged checks, VS Code tasks and release criteria | Owner review, licensing decision and rollback rehearsal before a release |

## Browser acceptance

Use the two local demo rooms in [DECISIONS.md](DECISIONS.md). The demo uses temporary data and simulated providers. The browser integration test is optional and separate from release verification. With a reviewed Playwright installation and its Chromium binary available, run `node browser_checks.js` from this folder. It starts its own temporary demo, restricts page requests to the generated loopback origin and checks both desktop and narrow screens. Do not point the script at a live journal. Check Back/Forward, keyboard focus, permissions, contrast, slow responses and a physical phone separately. An HTTP pass does not certify layout.

## Safe upgrade and recovery

1. Finish outstanding calls. Use desktop backup and verify the latest restore. A backup contains private plaintext. Keep an encrypted copy on a separate device.
2. Run `python -B verify_upgrade.py data/MERIT.db` from the original folder with the new verifier and modules available. It operates on a temporary SQLite backup, compares original row multisets, repeats setup and restores another copy. It prints counts and a content digest. Keep the digest separately with the trusted snapshot. Use `--expect DIGEST` when checking that exact snapshot. A later journal with additional events should have a different digest.
3. Test a clean installation in a separate directory. Keep the original installation and its matched journal available until acceptance. Do not run two writers against the same journal.
4. For rollback, quit the new service, preserve its latest data privately, then reopen the old build with its matched pre-upgrade journal. Reconcile later entries deliberately. A rollback cannot recall messages or reverse charges. Investigate unresolved deliveries before any resend.

## Replay and evaluation

Run `python -B replay_lab.py --demo --out review.html` for an aggregate HTML snapshot. For offline fixtures use `--input` with up to 50,000 UTF-8 JSON lines, each at most 1,024 bytes. A minimal complete attempt follows.

```json
{"v":1,"task":"t1","attempt":"a1","destination":"d1","seq":1,"state":"reserved"}
{"v":1,"task":"t1","attempt":"a1","destination":"d1","seq":2,"state":"started"}
{"v":1,"task":"t1","attempt":"a1","destination":"d1","seq":3,"state":"saved","receipt":"r1"}
```

IDs use up to 64 ASCII letters, digits, underscores or hyphens. Use opaque fixture IDs only. Each attempt starts at 1. Duplicate records collapse. A shared receipt quarantines every claimant before invalid transitions or missing sequences are considered. Uncertainty can resolve to saved or failed only with an evidence ID. The ID is a reference, not a verified signature. Replay never contacts a destination. A trusted adapter must authenticate and validate the source independently.

Run `python -B colosseum.py` for reproducible scoring. It shuffles opaque case IDs and option order and evaluates scripted choices against a frozen answer key. Strategies include one response, three independent votes and a scripted follow-up only for disagreement. The demo deliberately includes missing telemetry. Full-set counts and paired results answer different questions. Report corrected and regressed cases independently. Excluded calls still consume resources. Per-accepted cost is unavailable with missing charges or absent trials. These fixtures cannot rank real models.

## Sensor bench

Use a Visual Studio x64 developer prompt in the project root.

```bat
cl /nologo /std:c++17 /EHsc /W4 /WX /O2 sentinel\test_window.cpp
test_window.exe
cl /nologo /std:c++17 /EHsc /W4 /WX /O2 /Fe:merit_sensor_replay.exe sentinel\replay.cpp
python -B replay_sensor.py
python -B -m unittest -q test_receiver test_sensor_crash
```

Use `python -B sensor_review.py RECEIVER.db --report receiver.html` to inspect retained counts. Use `python -B sensor_review.py RECEIVER.db` to compare a single variant and keep the original explicitly. This requires a dedicated receiver database created by this version. No operation edits the MERIT journal or acknowledges a conflicting packet. Each reading can retain four variants, each channel 64, and each receiver 1,024. Decisions stay in the count. Overflow is a cumulative count of skipped deliveries and cannot identify which readings lost evidence. Keep the original database and take the receiver out of service for investigation if saturated. A device adapter still needs bounded retries and backoff. Use a known reference reading before checking connection loss, restart, stale ACK, and independent alert delivery.

## Integration and pilot decisions

- Use a dedicated Git worktree per independent change, with a task owner and a reviewed branch. A worktree does not isolate credentials or keep agents running. Orca remains a candidate for remote lifecycle management.
- Compare Magnitude with the existing local engine on the same assembled host, matched model, quantization and context. Record first-token latency, sustained tokens per second, RAM, VRAM and cold starts. Do not infer GPU performance from the SQLite test.
- Evaluate OpenUI against the existing script-free report. Compare bytes, rendering behavior and accessibility using aggregates only. Discord delivery stays off. Follow the original design guide in DESIGN.md and review licenses before importing examples from Awesome Design MD.
- For a first private pilot, measure whether decision evidence saves a reviewer time over manual copying. Count minutes, rework, exclusions and actual provider cost per accepted decision. A public case study could show the synthetic lost-acknowledgement test after review. Keep private screenshots and infrastructure identifiers out. Set prices only after measuring service, support and payment costs.

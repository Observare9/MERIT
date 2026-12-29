# MERIT 0.6 implementation notes

The room service persists fixed audiences in SQLite. Each send reserves its request ID and checks room membership in one write transaction before calling a provider. The receipt links the exact message chunks to that recipient. A failed call leaves an uncertain reservation and cannot be retried automatically. Authorizations cover individual calls only. The maximum of three steps is enforced by the browser workflow, not a global account budget. A new user action or another tab can start another workflow.

The team planner runs locally. It sends no bids and makes no model requests. The user selects a roster and review depth. Plain text routes inside that roster can run directly. The client requires a preview for added sources and an explicit approval for native team calls. Direct agent follow-ups can use a revocable in-memory grant scoped to the active chat, model, effort and history setting. The selected reviewer sees the lead’s output and is therefore a second opinion, not a blind independent measurement. App-created rooms, project recall, imported history and participant handoffs have separate tests. MCP reads cannot open protected rooms. Legacy clients and copies of the database remain outside this enforcement.

Desktop refresh checks a small revision marker and periodically reconciles all state. It pauses in hidden tabs. The canvas consumes actual events and per-tab progress, without additional model calls. The launcher and private companion use separate provider inventories. This release does not provision a public service, grant a VPS access to the journal, install a scheduler or synchronize provider sidebars.

### Local measurement

An isolated Windows loopback test with 1,000 synthetic chats, one shared roster and two test connections returned a 40-byte revision body compared with 240,399 bytes for the complete state. For 100 timed calls per endpoint after one warm-up, median round trips measured 3.01 ms and 12.53 ms respectively. These measurements cover local state checks only. They say nothing about model speed, inference costs or physical phone performance. Large responses initially stalled intermittently. Pacing Windows writes at 128 KiB boundaries completed all 101 full-state reads in the follow-up run.

## Prior design notes and future requirements

# MERIT • proposed operating design

The 0.4 desktop build has a local library, bounded chat context, five workflows, a user-confirmed draft and review flow, opt-in model adapters, offline Ollama support, a portable export and a standalone Travel client. The following sections describe the longer-term service design and release tests. No agent has been granted standing access.

## The first useful run

Start with one sensor incident. In any supported client, ask which readings are missing and what was already checked. An analyst examines selected telemetry. A reviewer looks for a contradictory explanation. Compare the answer against the source data. Record the decision, its source, what would change it and the next unresolved question. Reopen the run in another client the following day. Measure time saved finding context, plus whether the answer identifies the right unresolved question.

A future morning report can be scheduled through Hermes with a reviewed project, read-only inputs, output destination, budget, cadence and expiry. Alerting for critical conditions stays with dedicated monitoring.

## What to build next

1. **Native conversations.** Establish one test run in two actual clients. Use officially supported tools or an explicit paste. Verify which account, device and project can retrieve it. Save selected messages with speaker, timestamp, provider, exact excerpt or summary, source label and optional private deep link where supported. Never create a public share link to make a private pointer work. Show original-thread availability separately from saved excerpts. Test export, deletion and reinstallation.
2. **One private service.** Put a single owner of each journal on an always-on host. Keep SQLite on its local disk for a small single-writer workload. Add an authenticated gateway, per-project service identities and isolated storage. Keep credentials in a secrets store outside prompts. Clients get scoped, revocable access. Use an authenticated local bridge for private network access. A hosted connector needs its own supported route and privacy review. No public database or broker port.
3. **Live view.** Show tasks, parent and child agents, run owner, current stage, elapsed time, cost, output, objections and approvals in one timeline. Display last contact and the last committed sequence. Label saves as pending, saved, failed or outcome unknown. Include gaps, conflicts and stale decisions. Make source references openable. Allow per-run pause, cancel and export. The record covers visible exchanges and tool receipts only.
4. **Agent calls.** A model proposes a typed task with a fixed project, inputs, output contract, approved provider, permitted tools, budget and deadline. A coordinator enforces scope and total cost across descendants, prevents circular handoffs and checks cancellation. Record requested model and observed model separately. Mark unavailable metadata unknown. Do not silently substitute providers. Use supported APIs or tools and verify account terms for each integration. Keep independent work in isolated branches. Require tests and review before merging.
5. **Hermes alone handles unattended triggers.** Require an authenticated owner approval bound to an exact policy version, destination, action, limits, schedule, expiry and timezone. A changed version requires new consent. Check revocation, expiry, current policy version and remaining budget when creating, claiming and performing a job. A note, agent vote or checkpoint cannot serve as approval. Provide a global stop, per-schedule revocation and an independent audit log.
6. **Delivery and recovery.** Write the task and an outgoing event in one transaction. NATS can relay the event. Record accepted, claimed and completed separately. Deduplicate on task and attempt identifiers. Use expiring claims with fencing at the destination. Pass a stable idempotency key to an external service where supported. If a side effect may have succeeded before a disconnect, reconcile with the destination or require review before another attempt. On database restore change the journal generation, invalidate old cursors and pause outgoing work until reconciled.
7. **Mac and PC.** Keep the journal available even with the desktop asleep. Use a private network and restricted SSH for remote development. Keep power controls separate from model tools. Test sleep and wake from the LAN first, then through the Pi over the private network. Only allow the selected PC to be woken. Protect unsaved sessions and active jobs before any owner-requested shutdown. Verify hardware support separately for power-on after full shutdown.

## Release gates

- Reopen a native thread, transfer an exact selected quote to a second client and verify the quote, labels and correction on return. Deny raw reads by default. Revoke one device and verify that its next request fails. Verify another project returns no content.
- Disconnect mid-save and mid-delivery. Confirm a single journal receipt, a visible failed or uncertain capture in the client, ordered replay of 50 events and no repeated external action. Simulate loss of a worker after it performed the action. Test a backup restore and offline recovery.
- Test a hostile note requesting a schedule change. Test expired permissions, changed destinations, compromised client labels, nested budget exhaustion, cancellation, policy revocation while queued and refusal when the authorization service is unavailable.
- Run the worker under an isolated account. Verify denied access to unrelated volumes, synced notes, other project files and nonessential network destinations. Recheck hidden or unobservable processes and interrupted starts. Keep live deployment disabled while these checks are unresolved.
- Set retention per project. Verify deletion across search, snapshots, caches and backup expiry. Encrypt storage and backups. Restore to a clean machine before relying on the system.

## Improving the workflow

Compare solo work with an implementer plus independent reviewer across 20 representative issues. Give the reviewer the specification, diff and test evidence. Record escaped defects, rework, elapsed time, actual cost and user intervention. Keep model versions and task difficulty comparable. Turn confirmed failures into regression tests. Promote a routing rule or prompt only after it improves held-out results, with an owner-approved version and a rollback path. This improves the system around each model. Model training remains with its provider.


## Chat execution and recovery

The browser freezes a recipient list, effort levels and prompts before dispatch. One text round can run per room in a tab. A fair queue chooses another room when a slot becomes available. The tab and the HTTP server each admit at most three active model requests, with one per provider family and up to two for Claude Code. The server limit covers windows sharing one process. Independent desktop and phone processes have separate limits. A review or revision depends on its predecessor. A discussion has an opening barrier, then each model with a confirmed opening can read excerpts from the confirmed peers. A model cannot expand the roster.

The first SQLite transaction reserves the request and records prompt fragments. The provider runs outside the transaction. The second transaction commits the answer, scope, receipt, usage and group links together. A reservation with no completed answer must be treated as uncertain after a crash. The receipt endpoint validates room and provider, performs no model calls and supports recovery after an HTTP response is lost.

The browser can keep one interrupted round per room in session storage. Metadata includes the room namespace, participant and request IDs, stage, state, sequence and start time. On reopening, a recovery check reads the local journal. It does not reinstate agent permissions or execute unsent stages. Entries older than a day are ignored. The browser journal and the providers' native conversations have independent retention policies.

Incremental transcript reads use the active service and provider roster epoch, chat ID and last complete snapshot sequence. Prompt links can be amended when a concurrent reply arrives. A base mismatch triggers a full read. The browser checks event order before advancing the cursor and matches each reply to its prompt by the recorded call thread.

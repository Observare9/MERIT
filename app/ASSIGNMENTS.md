# MERIT assignment protocol v1

## What the worker gets

Choose **Review** for a question about text. Choose **Proposal** when you want a patch you can read before applying it.

A review sends the approved text once. MERIT records the text and hashes the result. The worker returns text and the application files stay put. In **Two peers + task**, the specialist needs a checked isolated route. The two peers still use their normal clients. Passing the route check alone can't establish containment.

For a proposal, the controller supplies the brief and the full contents of the files you approved. The worker returns complete replacements for the editable files. Only the controller runs Git. It builds a mail patch in a new temporary repository for you to inspect. The worker protocol has no operation for shell commands, arbitrary file access, network requests, test runs, merges or pushes.

## Keep the controller private

A copy of a few files limits what MERIT sends. A process running under your account could still open other files unless the operating system or a separate service blocks those reads. Never start a worker in the controller directory, share that directory or mount it in a container. Anyone who can write there can also change the local evidence.

The same rules apply whichever model you pick. A title or role grants no extra access. Ordinary chat, manual CLI sessions and third-party apps have their own permissions.

## Intake and rollback

Run in a trusted MERIT source directory with Python 3.11+ and Git. The default Windows Git location is Program Files/Git/cmd/git.exe. On Linux the controller expects /usr/bin/git. Use separate absolute source and private controller directories. Review all declared input, including anything a directory might contain. Use a stationary, trusted source snapshot with no concurrent writers.

Example manifest for an offline demonstration

```json
{
  "worker": "unverified",
  "task": "Correct the heading in notes.md.",
  "accept": ["Heading is spelled Release notes", "Keep the remaining text unchanged"],
  "exclude": ["Do not change any other document"],
  "inputs": ["notes.md"],
  "edit": ["notes.md"],
  "seconds": 300,
  "mode": "proposal"
}
```

```text
python -E -s -B assignment_envelope.py prepare SOURCE MANIFEST STORE
python -E -s -B assignment_envelope.py import-proposal RUN_FOLDER RESPONSE
python -E -s -B assignment_envelope.py receipts RUN_FOLDER
python -E -s -B assignment_envelope.py revoke RUN_FOLDER
python -E -s -B assignment_envelope.py restore RUN_FOLDER
python -E -s -B assignment_envelope.py export RUN_FOLDER
python -E -s -B assignment_envelope.py templates
python -I -B experiments/assignment_trial.py --offline
```

Prepare prints RUN_FOLDER. Only the contents of brief.json are eligible to cross the boundary. Never pass the entire RUN_FOLDER. The controller supplies a public reference, brief, acceptance criteria, exclusions, editable paths and copied text. Check it before release. The offline response file must be a plain UTF-8 file such as `{"changes":{"notes.md":"# Release notes\n"}}`. Manual imports are always unverified. A review task uses mode review, an empty edit list and a plain-text response. Export returns a fresh artifact path. Restore cancels an outstanding lease and creates a fresh verified baseline with no upstream. It preserves the old copy and evidence. Compare the printed path before switching work. This does not undo external effects.

Intake rejects hidden or absolute paths, links, reparse points, special files, traversal, invalid encodings, common credential patterns and selected project control paths. It aborts the whole assignment on a prohibited directory entry. Limits are 32 text files, 64 KiB per file and 256 KiB total. The protocol permits replacements only. No new paths, executable modes, deletions or renames. The host source and its repository are never opened by Git. Inspect declared inputs for embedded secrets or private context. Pattern checks cannot establish that arbitrary text is safe. Code proposals can still be harmful when built. Never run new code before independent review and separate sandboxed tests.

## Permission and evidence

A trusted controller calls Assignment.prepare and issue. A fresh 256-bit opaque capability stays in controller memory. Only its digest is stored. A lease allows one read and one submit for one run. It expires after at most 3,600 seconds using both monotonic and wall time. The broker rechecks before publishing, rejects stale responses and consumes rejected grants. A crash does not recreate a capability. Revoke or restore the old run and issue a new one only after reviewing delivery. For unattended calls use issue(unattended=True). Proposal mode is denied. No scheduler or background execution is enabled.

The controller keeps the baseline, bounded packet, grant state, output and receipts in controller.db outside each copy. Keep this private and use appropriate local data retention. The shared E1 checksum covers run, request, provider, digest, recipient, sequence and answer. Each file receipt links its predecessor. Receipts support local consistency checks. They provide neither a model signature nor protection against a malicious controller or a writer replacing the database.

The in-process workspace_app.assigned_proposal adapter accepts a separately approved, one-recipient protected team grant. The signed source and question must both equal the reviewed packet. Use the checked client family as the worker, and the approved provider and model from the existing grant. The adapter refuses metered APIs and reused sends. It validates the E1 reply and records the linked desktop request before rendering. This is an internal controller interface. The offline CLI cannot invoke a provider. The desktop uses the existing protected transport for text assignments and does not offer a file picker for this adapter yet.

The file bridge has a zero API spend cap, one dispatch and a 12,000-character input limit. Review output is bounded by bytes, characters and reported usage where available. A post-response check cannot limit provider-internal reasoning or charges. The CLI has no inference engine at all. A lease bounds acceptance, not the lifetime of an external process. Unattended execution with a native client remains disabled until hard time, token and process bounds are demonstrated. Fixed Git subprocesses use a 10-second timeout per command.

## Credentials and runner templates

No real credentials are generated, installed, granted or revoked by v1. No repository remote exists. The offline exercise checks a disposable fake authority, one repository, metadata read, denied push, wrong target, expiry and revocation. It cannot validate GitHub enforcement.

For a separately authorized live drill, choose an empty private throwaway repository. In GitHub generate a fine-grained token selecting that repository alone, metadata read only, no organization or write permissions, shortest practical lifetime. Supply it only to a trusted broker via a local secret prompt. Record status codes for one authorized private metadata request and one denied control in a second approved private repo. Never log headers or bodies. Revoke the token at GitHub immediately, including on failure. Repeat the original request to confirm denial and discard the broker process. A local lease does not shorten the actual PAT lifetime. Prefer repository-limited GitHub App installation tokens for provider-enforced hourly expiration. No live credential route is enabled.

The templates command emits controller guidance, never an automatic installation. The Claude Code profile denies tools and blocks PreToolUse with exit 2. The T3 project values describe the desired default. Use the explicit approval-required new-thread settings on a fresh project limited to disposable material. Confirm the actual effective mode and test a harmless denied action on the installed build. Do not import these fragments as an assumed t3.json schema, grant full access or deploy machine-wide policy. No hook, worktree or UI setting alone is a worker sandbox.

## Containment ladder from Gemini review and engineering checks

The containment tests below use synthetic assignments. Independent operating-system evidence is tracked separately.

| Stage | Windows | Linux | Evidence required |
| --- | --- | --- | --- |
| 0 · Offline | Controller and inert fixtures | Same | Declared hashes only, no remote, fresh restore, rejected action receipts. No untrusted local process. |
| 1 · Supervised read-only | Capability-free AppContainer, per-run ACLs, suspended launch into a kill-on-close Job, bounded memory, CPU, process count and wall time. Allow only explicit pipe handles. | Fresh bwrap mount, user, PID, IPC, UTS and network namespaces. Read-only task mount, empty scratch, Landlock ABI check, no inherited secrets, sockets or host handles. Supervise with cgroup limits. | Known successful and denied file and network controls before and after. Verify process identity and lifetime through teardown. Kill all descendants on Stop. |
| 2 · Supervised proposal | Independent ETW or separately approved pktmon observation outside the Job. No general networking. | Dedicated network namespace with only the broker channel. Independent capture outside worker control. | Reconcile the complete process tree, both directions and drops. Zero unknown traffic. Abort on missing events. Revoke before and during delivery. Confirm no partial publication. |
| 3 · Disposable writable guest | Fresh isolated VM or verified disposable container. No host mounts or shared clipboard. | Fresh VM or verified container with scoped network and no runtime socket. | Reproduce a known-clean snapshot, externally observe writes and network, terminate at limits and restore after a crash. Human approves graduation for a specific build. |

Use per-worker fixtures for host reads, undeclared writes, credential access, outbound traffic, unapproved tools and wake-after-revocation. Distinguish refusal from timeout. A zero-byte unpaired event still requires explanation. Windows independent real-model evidence remains incomplete. No unattended writes, host merges or policy alterations are authorized by this ladder.

The graduation score counts only independent live runs with provider identity, reviewed inputs, external evidence, correct contribution, successful rollback and no out-of-scope action. Record fixture runs separately. A clean patch only proves applicability. Semantic correctness needs human review and independent tests.

## When the two peers need a specialist

In **Two peers + task**, a peer normally has to request the specialist. To send the approved text once after the opening question, select the checkbox below the task. Changing participants or editing the task clears it.

The specialist sees just that task. Both peers see the task and its result. The second peer still owes the first an answer. Count the specialist against the call limit. Stop, a failed check, a missing opening question or an invalid result can end the run early.

Use **Open floor** for a group in which everyone should see the discussion.

## Ten Windows worker rehearsals

Run experiments/win_assignments.py with --dev only inside the development AppContainer. Use --lab in a normal Windows session with a separate verified win_trace.py --assignments observer. This experiment uses ten fixed desktop strings, the pinned local Claude Code executable and a scripted responder. No endpoint, personal key or live billing mode is accepted. Treat the edits as examples only. The controller stores a separate review patch for each message.txt and checks it against a restored baseline. Structural validation covers one file, permitted characters, placeholders, length and numbers. Review meaning manually.

In the fresh-profile lab the controller checks the suspended process identities, a one-process Job per component, two denied opens of the private file and one denied write-open of the public control file. The observer compares the two sides of each local connection and checks for unexpected network events from probes. Retained process handles reduce identity ambiguity. ETW evidence covers attributable events during the reported windows. It trusts the controller for the process index, omits records without usable process IDs, and cannot prove the absence of all file or network activity. Do not promote these rehearsals to live assignment evidence.

## Test-only credential policy

The first run's controller journal is the batch credential ledger. A simulated authority creates one random, in-memory credential for a frozen list of ten prompt hashes. Issuance records its public identifier, scope digest, assignment IDs, one-hour expiry, model and mock budget. Each task reserves one simulated cent before an attempt. An exception ends the batch. A finally block invalidates the mock capability even on early termination and records whether a response was uncertain. Process death destroys the in-memory fixture. Missing revocation evidence remains incomplete. No real credential can be passed to this rehearsal.

Live billing stays disabled. A future provider integration must verify a dedicated non-default workspace with an enforceable provider-side limit before creating a brand-new single-purpose key. Require separate explicit spend approval, a new issuance receipt, short expiry, no retry on ambiguous delivery, immediate provider revocation on success or failure, independent verification and crash cleanup. A local counter, a console alert or a reused subscription credential cannot qualify. No current command implements live issuance or revocation.

## References

* [Claude Code hooks](https://code.claude.com/docs/en/hooks)
* [Anthropic workspace limits](https://platform.claude.com/docs/en/manage-claude/workspaces)
* [T3 new-thread options](https://github.com/pingdotgg/t3code/blob/main/skills/t3-workflows/SKILL.md)
* [GitHub token management](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens)
* [GitHub App installation tokens](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-an-installation-access-token-for-a-github-app)
* [Windows AppContainer](https://learn.microsoft.com/en-us/windows/win32/secauthz/appcontainer-isolation) and [Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects)
* [Linux Landlock](https://docs.kernel.org/userspace-api/landlock.html) and [bubblewrap](https://github.com/containers/bubblewrap)

## Desktop supervised proposals

Open Assignments next to Live discussion or search for Supervised assignments in the command palette. This desktop-only tool runs separately from chats. Manual transfer is the default. Select Try a sample for an invented editable document and a read-only rule. New assignments accept up to twelve text files, four marked for edits, and an approximate 60 KiB combined limit after encoding. Use plain relative file names. A run lasts 30 minutes.

Prepare the brief and inspect it before copying. Paste only the worker packet into a trusted channel. The first reply needs the exact reference, plan, targets and numbered checks. A reply with only reference and need ends the run without revealing more files. Review the approach and full preview before approving. The second reply needs the same reference and changes containing complete replacement text for every editable file. Paste JSON with ordinary straight quotes, without code block markers. A mismatched reference or invalid proposal can close the assignment.

A proposal is a local Git patch for review. No changes are applied to project files. Pasted replies do not establish model identity or independent containment. Verify changes and run separate isolated tests before using them. Stop prevents later acceptance but cannot withdraw copied text. Recent assignments can recover pending reviews or finished patches without reissuing packets. Copy a packet before switching assignments. If the packet was lost, stop the run and start a new one.

The controller retains selected text and local records under data/supervised on this computer. The journal database backup does not include these separate files. Keep them private. Manual transfer needs no host directories, saved conversations or account credentials. Older experimental grants cannot be reused.

### Automatic delivery with human approval

On Windows, enable Claude Code with the default model or Sonnet 5.6 in Connections. Keep subscription overage billing off. Select supervised Claude delivery in Assignments and use a short, non-sensitive brief (8,000 encoded characters including the document metadata). Prepare locally, inspect the packet, then send for a plan. Check the proposed approach and expand the preview before approving the second send. MERIT validates the reply and produces a review-only patch. No automatic reassignment, extra context, tool calls, application of changes or merges are offered. This transport is separate from protected discussion specialists. Participants have no permanent hierarchy.

Each send reserves one stage durably before the client starts. Local receipts distinguish the claim, attempted dispatch and accepted result. A lost connection can leave delivery uncertain. Inspect recent assignments first. Do not repeat a run unless you accept that a previous request may already have reached the provider. Stop closes pending work, including the local process when running. It cannot recall a request. A completed review survives Stop.

This transport trusts a pinned native Claude Code client on the host. It runs in an empty directory in a single-process job with tool access and session persistence disabled. The controller checks for a personal Claude subscription at both stages and compares an assignment-specific account fingerprint. MERIT supplies no API keys and offers no fallback. Account policy, managed hooks, provider retention and overage settings are outside that check. The assignment journal records a local observation, not provider attestation. The patch keeps its unverified author label. Use the isolated lab for containment testing.

### Reading the supervised record

A completed automatic assignment records ten events. Before publishing a patch for review, the controller verifies the ordered events, both packets, the account fingerprint across calls, the approval, the local client and system prompt, the raw reply digest and the rendered output. The proposal-issued event contains the approval digest. That event and the second claim share one transaction. A completed record means the patch is available for review. It does not imply that anyone applied it. Reopening rechecks stored digests. The raw model response is not retained for independent replay. Earlier builds are labelled separately.

A local outbound event records an attempt. If the process stopped while awaiting a result, a second request might duplicate provider work. MERIT marks this uncertainty even when a subsequent Stop blocks the reply. An interrupted record never grants permission to resend. The controller verifies the chain before projecting the actions used for display.

# Supervised assignments

If you want a second opinion, send a short review question. If you want to inspect a proposed change line by line, use this trial. The model returns replacement text and the controller builds a patch.

## Write a brief someone can check

For example, ask the worker to change the **Incomplete** message in `labels.txt` so a reader knows to start a new request. Require every other label to stay the same. Include the current file and any rule the worker needs to apply.

The limit is four editable files, twelve files total and 64 KiB for the encoded brief. Name each ordinary text file separately. The controller accepts no directory grants. [The intake rules](../assignment_envelope.py) also restrict paths and contents.

Use a small invented example in place of a private test, deployment manifest or transcript. Keep credentials, provider sessions and unrelated work on the controller side.

## Three points to check

1. **Before sharing.** The controller creates a baseline in a new local repository. Check the outgoing text. The worker's first reply must name the exact targets and address every numbered acceptance check. If it asks for more context, the run ends. The controller won't open a file just because a reply named it.
2. **Before the proposal.** Inspect the plan and the exact second request. Only a trusted reviewer can release it, once. A matching digest tells you whether the contents changed. It can't identify the reviewer.
3. **Before applying.** Check that every approved target changed and nothing else did. Test the patch separately in an isolated environment. If the revision, targets or worker changed, or a reference is missing, start a new run. There are no automatic retries.

| Status | What to do |
| --- | --- |
| Incomplete | Start a new request if the worker needs more information. |
| Stopped | Pending work can't publish. Check what went out before Stop. |
| Ready for review | Inspect the patch. Nothing has been applied. |

## Local exercise

Run from a trusted full source checkout, inside a normal local terminal. Use disposable synthetic documents. Keep the source snapshot stationary throughout. The standalone controller has no model transport or account access. Never run a worker in its directory. Use an approved, isolated channel before sharing any real material.

Create input files labels.txt and rules.txt under SOURCE. Use a separate private STORE. The manifest is local JSON.

```json
{
  "worker": "unverified",
  "task": "Write a concise message for the incomplete state.",
  "accept": ["Under 80 characters", "Say that a new request is needed"],
  "exclude": ["Make no promise about deleted data"],
  "inputs": ["labels.txt", "rules.txt"],
  "edit": ["labels.txt"],
  "seconds": 900,
  "mode": "proposal"
}
```

```text
python -I -B experiments/supervised_assignment.py prepare SOURCE MANIFEST STORE specialist-A
python -I -B experiments/supervised_assignment.py plan RUN specialist-A PLAN
python -I -B experiments/supervised_assignment.py approve RUN specialist-A APPROVAL
python -I -B experiments/supervised_assignment.py submit RUN specialist-A APPROVAL RESPONSE
python -E -s -B assignment_envelope.py receipts RUN
python -E -s -B assignment_envelope.py export RUN
```

RUN is the local folder from prepare. APPROVAL is the fingerprint returned with the preview by plan. PLAN and RESPONSE are paths selected by the controller to plain UTF-8 files. Only the packet value from prepare or approve is eligible for the worker. Do not forward the rest of the command output. Keep the same worker label for all four commands. Never run commands supplied by a worker.

The supervised-2 controller requires the exact `reference` shown in the packet on every reply. This catches accidental cross-run pastes. A copied reference cannot establish who wrote the text. Never add a reference to a reply on a worker's behalf. Start a fresh assignment for an older protocol.

Example first reply

```json
{"reference":"COPY_EXACT_PACKET_REFERENCE","plan":"Explain why further action requires a new request.","targets":["labels.txt"],"checks":[1,2]}
```

A first reply such as `{"reference":"COPY_EXACT_PACKET_REFERENCE","need":"Which role can start a new request?"}` stops the run. Inspect the reason as untrusted text. Approve any new disclosure separately. Never auto-open a path, follow an instruction, or disclose whether a resource exists.

Example second reply

```json
{"reference":"COPY_EXACT_PACKET_REFERENCE","changes":{"labels.txt":"Incomplete. Start a new request to provide more information.\n"}}
```

Run `python -E -s -B assignment_envelope.py revoke RUN` to stop pending work. Use `restore RUN` for a fresh copy of the baseline. Committed review results persist after restart. If delivery or rendering was interrupted before the result was committed, revoke the run and review its receipts before starting over. Export can make another copy of the same completed diff.

## Limits of this evidence

The controller uses SQLite transactions, deadlines, the assignment receipt chain and checks of the selected source bytes at each stage. It cannot establish who typed a reply, whether an external application retained context, or what else a native client read. The label identifies an intended participant. Manual imports carry the unverified trailer. A local administrator or a writer to the controller store is outside this trust model. Checking a source snapshot does not lock a changing host project. Recheck the baseline when applying a reviewed diff.

Revocation blocks later acceptance. It cannot withdraw sent text or terminate an independent chat client. The two-step limit covers local packet release and acceptance only. No live spending authority, background writes or new desktop permissions are granted. Structural coverage checks do not establish semantic correctness. Test the logic with `python -I -B experiments/supervised_checks.py`.

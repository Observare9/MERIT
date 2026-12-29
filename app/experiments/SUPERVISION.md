# Supervised assignments

Use a narrow brief for a quick review. Use this trial for a larger contribution with a reviewable diff. A worker can be any provider. Choose the participant for the task. Its name never grants permission.

## What to include

Give the worker the desired outcome, a reason it matters, measurable acceptance checks and explicit exclusions. Include the complete text of the editable targets and only the directly relevant reference material. A small interface description, an example of the expected output, or an approved test case often provides enough context. A short invariant such as “Stop must prevent pending publication” can save a round of questions.

Start with a few selected files. The trial accepts up to four editable targets, twelve files in total and 64 KiB of encoded brief. Every input must be an individually declared ordinary text file. The path and content restrictions in assignment_envelope.py still apply. No directory grants. Give a fresh, human-reviewed example in place of a private test, deployment manifest or personal transcript. Keep credentials, provider sessions, unrelated work and authority to operate outside the assignment on the controller side.

## Where to check in

1. The controller captures a stable baseline in a new local repository. Review the packet before sharing it. The first response is a short plan with the exact target list and all acceptance check numbers. A missing-context request ends the assignment. The controller never looks up a file named in a response.
2. Inspect the plan and exact second packet locally. When the plan is sound and within the approved scope, a trusted reviewer releases the proposal step once. No recurring requests for permission inside that step. Only the reviewer can invoke approval. A digest is a consistency check, never proof of identity or a password.
3. Inspect the returned patch and test it separately under containment before applying it. Each approved path must change, and all other paths must remain untouched. A different source revision, target list, worker, or missing reference requires a new run. No automatic retries.

Use these messages for a reviewer-facing summary.

| State | Meaning |
| --- | --- |
| Incomplete | A reviewer must start a new request to add information. |
| Stopped | Pending work cannot publish. Check earlier work or sent messages separately. |
| Ready for review | A proposal is available. Nothing has been applied. |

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

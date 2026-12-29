# Decision review in MERIT 0.15

**Decision review** records separate reviews, critiques and votes on a proposal you supply. For the chat in which models question one another and write their own proposal, see [Open floor](README.md).

## What happened in two desktop runs

In the first run, three participants reviewed the proposal independently, critiqued one another's reviews and voted. Two approved and one wanted a revision. Each then had a chance to challenge the result. The split held.

In the second run, three requests were still outstanding when the operator pressed Stop. All three replies came back late. Both outcomes survived a restart and a restore from a local backup. Power loss and recovery on another machine remain untested.

## Stop and recovery

**Stop** blocks further sends. A submitted request can still finish. Progress stays provisional until MERIT verifies the saved receipts. To inspect what went out, reopen **Decision review** above the conversation and expand **Exact prompt**.

The journal records the last committed event sequence when a review stops or a challenge closes. Each has its own boundary. A later reply stays in the local journal for audit. MERIT excludes its entire turn from automatic history, participant handoffs, prompt attachments and participant memory, including previously saved references. The raw local backup still contains the exchange. Copies already exported to other applications remain outside MERIT's control.

Open a desktop chat with three connected participants from distinct provider families and choose **Decision review** above the conversation. For example, select ChatGPT, Claude and an Antigravity agent. ChatGPT and Codex count as one family. Direct APIs and Hermes are excluded. Native agents retain their own permissions, account limits, tools, hooks and history. The request for text only is an instruction to the agent. MERIT cannot enforce a sandbox inside the provider.

Enter a concrete proposal and any evidence you want all three to see. For example, "Should we switch to incremental backups if the restore drill passes?" Freeze the proposal. Nothing has been sent yet. Use one chat per proposal.

1. Review each outgoing message. The first three calls receive the proposal independently.
2. Check the receipts and read the responses. Each critique gets all three initial responses. Each participant is asked to address both peers.
3. Each voter receives all six earlier contributions. Inspect what will be shared, including anything introduced by a reviewer. Approve the final stage to request votes and reasons.

The stage button sends only the messages listed. Check each native agent permission again for each stage. The three stages use up to nine logical calls. A separately approved challenge can bring the total to twelve. The provider may have its own billing, retry or tool behavior. MERIT adds no other history to the packets. The review stays in the normal local chat, so later chat exports, history sharing or memory selections can include its contents.

## Reading results

A complete result shows each vote and its reason. Two approvals or two revision votes establish a majority. Abstentions never establish a recommendation. An even split or too many abstentions means no majority. No vote runs code, changes settings, grants tool access or approves spending.

MERIT checks the receipt owner, recorded input, exact earlier replies and ballot format. It cannot check that a reviewer understood its peers or that the provider used a particular account or model beyond the connection information available. The checksum helps detect inconsistent stored content. It does not authenticate a database against someone who can rewrite it.

A ballot must be one line such as `REVISE | The restore test still fails.` The other choices are APPROVE and ABSTAIN. A malformed ballot, missing proof, reply over 1,200 characters, uncertain attempt or oversized packet blocks completion. There is no guessing, truncation or second vote. Use a new chat for a revised proposal.

## Resolving disagreement

When the verified vote is split, **Prepare three challenges** previews one follow-up per seat. Review each packet for private details. Ballots can reveal identities even when the headers omit names. Approve sending separately. Each reviewer is asked for an objection and a test. The original tally remains visible. No further round starts automatically.

If a reply is uncertain, inspect the provider history first. **End follow-up and exclude later replies** freezes which replies count. Later receipts remain in the audit history. Acknowledge the exclusion when confirming a decision.

With the original reviewers connected, choose Accept, Revise or Defer, select a verified reply, explain your reasoning and choose **Review decision**. Verify the citation and outcome before **Confirm final local decision**. This saves one final local note. Nothing is sent or executed. If another window changes the evidence, inspect it again. Start a new review to revisit a final decision.

## Recovery

Closing the dialog leaves submitted calls running. **Check receipts** and reopening are read-only. Only never-attempted seats in the current stage can be sent with fresh approval. After an interrupted process, inspect the original provider history before starting a new review. **Stop review** permanently closes an incomplete review. Calls already reserved can finish, and later receipts stay in the chat as audit evidence. A completed result is final.

## Joint review record

| Rounds | Finding | Implemented decision |
| --- | --- | --- |
| 20–21 | Claude favored keeping late receipts. Gemini initially proposed rejecting them. | All three agreed to retain evidence while suppressing a result after Stop. |
| 22–24 | Gemini raised a possible single re-ask. Claude and ChatGPT raised fairness and call count concerns. | All three voted for one attempt per seat and stage. An invalid response blocks the result. |
| 25–26 | A duplicate timed out behind three busy model slots. | Gemini suggested rejecting duplicates before the queue. Claude requested a second check under the database lock. Both are implemented. |
| 27 | Claude requested process-exit testing. Gemini requested late ballots after reopening. | Preserve the original reservation across restarts and show unresolved attempts as uncertain. |
| 28–29 | Both reviewers requested a real browser run. The local test server could not be reached from the browser. | All three approved an internal preview only. Final sign-off remains open. |

## Browser acceptance check

From the extracted preview, `python -B review_demo.py` prints two local links. Both use a temporary database and simulated providers. Choose **Decision review**. Check previews at full width and in a narrow window. Verify the native approval starts unchecked after reload and Back/Forward navigation. In the first chat, run all three stages and verify two approvals, one revision and all reasons. Check that pressing Enter twice cannot repeat a send. Preview the challenges, verify the count remains nine, approve once and confirm twelve distinct sends. Record a deferral with evidence. Reload and verify the note and original vote persist. In the second, use the exact word `delay-test` in the proposal. At the final vote, close and reopen the dialog, stop within 25 seconds and reload. Check for one valid ballot, two late audit receipts and no result. Quit the test server with Ctrl+C.

## Local verification

Run `python -B -m unittest test_council test_review_recovery` and `node test_council.js`. For the extended drill, run `python -B test_review_recovery.py`. It creates 130 temporary databases, exits child processes at five transaction boundaries across all twelve positions, and compares separate simulated call logs against database integrity, receipt counts and review state. This tests process exits. Physical power loss and real model behavior require separate checks.

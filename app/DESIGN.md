# MERIT 0.12 · Why use this workspace?

The useful test is a decision you would otherwise copy between several apps. Keep the first answer, identify one concrete objection, see how the author responds and leave with a decision you can revisit. A single model remains appropriate for a quick question. The chat never needs an extra call to display activity, compare text or total reported usage.

## Try a real decision

1. Open a Handpicked chat with two models. Use a public specification or a small, non-sensitive test case.
2. Ask the lead to propose a minimum viable test. For example, given a telemetry publisher that can retry a reading after a disconnect, what would prove the dashboard counted the reading once?
3. Assign a reviewer to find a false pass. A useful objection identifies exactly what the proposed test could miss. Choose a limit of two calls or allow a conditional revision if available.
4. Inspect Compare. A matching answer from another model is not independent evidence. Check the measurement yourself. Preserve the decision and its validation criteria as a checkpoint.
5. Choose Continue elsewhere and inspect the destination-specific transcript. Only copy it if you want that app to receive it. Shared excerpts already delivered to the chosen participant can appear in that transcript.

## Native memory boundaries

The desktop's memory panel belongs to one participant in one room. Reading the panel never dispatches a model. The source picker identifies each exchange and separates incoming replies from outgoing prompts. Highlighting text does not pin it. Pinning does not share it. The preview shows the exact file, including historical quotes and their source turns. Use one reviewed file per destination. Recipients can retain downloaded copies.

The optional local MCP reader accepts one file matching the approved digest. A missing or modified file produces an error on the next read. Reinstating identical bytes makes the snapshot readable again. A provider account change may be undetectable for some routes. The person setting up the client must check its active account and allowed audience.

## Interface rules for new controls

Use existing theme variables for ink, borders and backgrounds. Preserve the current font controls. Allow long filenames, IDs and quotes to wrap. Put sender and turn number next to each selection. At narrow widths, stack the two source selectors, allow controls to wrap and keep their accessible names. A long excerpt may scroll inside its preview. Never force the whole page to scroll sideways.

Use literal status text and numeric values for backup age, queue loss, budget and delivery state. Keep stale, paused and failed indicators independent so one cannot hide another. Show unavailable metrics as unknown. Keep consent, spending, routing and restore buttons under deterministic app control. A generated summary cannot authorize a call or mark a test passed.

| Connection | What this build does | Where to continue |
| --- | --- | --- |
| ChatGPT plan | Uses the signed-in plan and requests non-stored responses. No native chat creation or account memory write. | Copy the selected transcript into ChatGPT. |
| Claude Code | Requests no session persistence by default. Optional retention creates local CLI history. | Use the offered resume command when available or paste into Claude. |
| Codex | Uses ephemeral sessions by default. Saving a session is optional. | Use the local resume command if offered. |
| Antigravity | The native agent can keep an individual exchange under its own settings. | Resume its native session when available. There is no Gemini Apps mirror. |
| Hermes | A manual handoff is copied into a DM. A configured live connector sends the approved message to the remote harness. | Hermes governs its own memory. Importing a snapshot into MERIT does not update Hermes. |
| Private archive | Local searchable plaintext index. Excluded from automatic context, the phone bridge, release archive and ordinary workspace exports. | A copied excerpt becomes ordinary chat content. Keep its audience narrow. |

The direct-send shortcut controls what MERIT adds to a prompt. Any provider can apply its existing account settings. Existing chat membership stays fixed. Direct messages in a shared room may enter later shared context. Use a solo chat for isolation.

## Reference applications

- [Antigravity side panel](https://antigravity.google/docs/side-panel/) and [change review](https://antigravity.google/docs/review-changes/) informed the separate reading rail and line comparison.
- [ChatGPT writing and code blocks](https://help.openai.com/en/articles/20001246-working-with-writing-blocks-and-code-blocks-in-chatgpt) informed per-block copy, inert text downloads and the focused reader.
- [Claude artifacts](https://support.claude.com/en/articles/17153992-what-are-artifacts-and-how-do-i-use-them) informed the separation of durable output from the conversation.
- [ChatGPT sign-in](https://developers.openai.com/cookbook/articles/sign-in-with-chatgpt), [ChatGPT memory](https://help.openai.com/en/articles/8590148-memory-in-chatgpt), [Claude Code options](https://code.claude.com/docs/en/cli-reference), [Claude memory](https://support.claude.com/en/articles/11817273) and [Gemini past chats](https://support.google.com/gemini/answer/16598469) describe separate product capabilities. MERIT’s own adapters determine what it sends.
- [Japan Digital Agency DS-930](https://www.digital.go.jp/press/f6c7d91a-85ac-48ce-b5d8-c6dbb2495c79) emphasizes human responsibility and validation. The [community discussion](https://www.reddit.com/r/vibecoding/comments/1yoqwv1/) is a secondary source. Treat a public multi-user deployment as a separate engineering task. An archive-free release alone does not establish tenant isolation.

## Repository review

These are reviewed files and short Git blob identifiers, not dependencies or commit pins.

1. [LLM Council](https://github.com/karpathy/llm-council/blob/master/backend/council.py) · `5069abec98` — The ranking stage hides author names before peer review. A blind review can reduce brand bias. MERIT currently gives the reviewer the initial request and draft, so an objection should cite the actual disputed text.
2. [Open WebUI](https://github.com/open-webui/open-webui/blob/main/src/lib/components/chat/Messages.svelte) · `949bd39daf` — The message list handles scroll position and branching explicitly. Readers should be able to look up an earlier reply without being dragged down by the next answer.
3. [assistant-ui](https://github.com/assistant-ui/assistant-ui/blob/main/README.md) · `7ec3b7dbed` — The library separates thread layout, composer controls and message actions. In MERIT, keeping controls in a stable position also prevents pointer movement from shifting the click target.
4. [Promptfoo](https://github.com/promptfoo/promptfoo/blob/main/README.md) · `2a56017c26` — A comparison needs repeatable cases and a quality rubric. Missing usage counts must remain unknown.
5. [Vercel AI SDK](https://github.com/vercel/ai/blob/main/packages/ai/src/ui/ui-messages.ts) · `4ba407f194` — A UI message can contain distinct streaming and completed parts. MERIT currently receives complete replies, so a pending request appears separately from the journal.
6. [LibreChat](https://github.com/LibreChat-AI/LibreChat/blob/main/README.md) · `a3a13963d8` — Its connector and approval examples suggest keeping recipient choice distinct from granting capabilities. A model in a room has no blanket permission to run tools.
7. [Cline](https://github.com/cline/cline/blob/main/README.md) · `1b870599c7` — The plan and act distinction is useful for reviewing proposed work. MERIT can preview the proposed route before sending. It cannot override a native agent’s existing privileges.
8. [Codex app server](https://github.com/openai/codex/blob/main/codex-rs/app-server/README.md) · `46717940a3` — Approvals are bound to particular requests. MERIT’s quick-send permission only covers plain messages to one provider, chat and effort. It does not answer external approval prompts.

## How to benchmark the team

Freeze a dozen sanitized examples from one kind of work. Define pass criteria before generating any answers. Compare one model with a two-model review on the same examples. Use the same context, effort and usage budget. Remove identifying labels and shuffle the outputs when scoring. This is a suggested experiment. It has not been run on the owner’s accounts.

| Measure | Record |
| --- | --- |
| Quality | Cases passing all checks on the first submission divided by all cases. Count failures and timeouts. |
| Review benefit | Wrong drafts corrected and good drafts made worse, counted separately. |
| Time | Median and slowest end-to-end completion time, including retries. |
| Usage | Actual charge or comparable provider units per accepted answer. Keep cached, input, output and missing figures distinct. |
| Privacy | Zero disclosures outside the chosen audience, including synthetic markers in private history. Inspect the outgoing request before delivery. |

Run the smallest group that meets the quality threshold. Separate provider tokens, subscription limits and actual costs. No tokens-to-dollars estimate is implied. Do not change production routing on the strength of a short demo.

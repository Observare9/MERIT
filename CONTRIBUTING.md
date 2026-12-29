# Working on MERIT

Start with one behavior you can describe in a sentence. For example, "Stop arrived while the specialist was answering, and its late reply reopened the thread." Write the smallest reproduction you can. Use invented text and temporary storage.

## One change at a time

1. Branch from a clean `main` with `git switch -c fix/late-reply`. Use a name that describes your change.
2. Add the regression alongside the code it exercises. Check that it fails for the intended reason. Make the fix, then run the focused tests again.
3. Stage specific files. Review `git diff --cached` and `git diff --cached --check`. Run the quick check below. Commit one coherent change with a subject that names the behavior. Keep unrelated cleanup on a separate branch.
4. Run the history check on the commit. Include the commit ID, what passed, what you skipped and how to undo the change in the [review](.github/pull_request_template.md). Review the exact outgoing commits before sharing them.

```sh
python -I -B tools/check.py
git commit -m "Discard a late specialist reply after Stop"
python -I -B tools/check.py --history
```

The example subject is illustrative. Use your own. The quick check requires every tracked edit to be staged and no unreviewed new files. It checks the index, source inventory, contributor links, workflow format and demo tests. History mode also requires a clean, full clone.

## When files change

Edit [source-files.txt](source-files.txt) only when paths change. Include new paths explicitly, one per line, sorted by exact spelling. Stage the inventory alongside the files. If a tracked path disappears, review every prior version of it before listing its exact former path in `RETIRED` in [preflight.py](app/preflight.py). Its old contents remain subject to checks. Never retire a secret to clear an error.

Use `app/` for the desktop, `app/experiments/` for repeatable lab work, `tools/` for contributor utilities and `docs/` for the short tour. Put evidence from the same investigation on the same page. Keep raw captures, archives and personal journals outside this checkout.

## Before merging

On a trusted Windows checkout with Python 3.14, Node 24 and Git, run `python -I -B tools/check.py --history --full` from a normal terminal. This adds an offline build, desktop tests and recovery rehearsal. A runtime change can alter the expected build fingerprint. Inspect the changed runtime files against the previous commit before updating that expectation in [the launcher](app/experiments/os_launch.py).

Review workflow edits and test changes as carefully as application code. Run the [dedicated scans](SECURITY.md) before sharing. Keep a branch review separate from installing a build. Revert a faulty commit with a reviewed `git revert` and repeat the checks. Reverting code doesn't undo changes to a journal.

## Examples and attribution

I use AI assistants for implementation, review and research. ChatGPT helped build and test the reader. Gemini and Claude reviewed the handoff design and suggested counterexamples. Hermes reviewed the earlier walkthrough. The recorded discussions use invented problems, with the instructions and generated answers available separately. The scripted tests still use fixed answers so a change in routing is easy to spot.

Before adding an example, review every prompt and reply, including the last one. Use invented facts. Omit account identifiers, raw journals and provider credentials. Explain the source, how much guidance was given and what the checks can establish. Review the complete diff before updating the regression digest in [the reader tests](tools/test_conversations.py).

The screenshot is pinned by its exact contents. Inspect it at full size and check metadata before changing the current digest in [check_index.py](app/check_index.py). Keep earlier approved hashes for history checks. The scripted GIF was retired. A matching digest identifies bytes, not permission to share them.

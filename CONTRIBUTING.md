# Working on MERIT

A good bug report tells me where to put the breakpoint. For example, “I hit Stop while the specialist was answering. Its reply came back after Stop and reopened the discussion.” Include the steps, what you expected, and which part you could reproduce. Use made-up prompts and a temporary journal.

For private reports, follow [Security](SECURITY.md).

## Make one change easy to review

1. Start from a clean `main`. Give the branch a name like `fix/late-reply`.
2. For a bug, write a test that fails for the reason you saw. Make the fix and run that test again. Keep unrelated cleanup off the branch.
3. Stage the files by name. Read `git diff --cached` and run `git diff --cached --check`. The quick check below compares the index with the inventory and runs the demo tests. Unstaged changes and unreviewed files will stop it.
4. Commit the change locally. Check the full history from a clean clone. Include the commit ID, commands, results, skipped checks and rollback steps in the [review](.github/pull_request_template.md). Read every outgoing commit before you share it.

Here's what that sequence looks like for the Stop example.

```sh
python -I -B tools/check.py
git commit -m "Discard a late specialist reply after Stop"
python -I -B tools/check.py --history
```

The history check needs a full clone. It also checks the workflow and the links in the contributor guides.

## When files change

Keep the top level small. The desktop lives in `app/`, experiments in `app/experiments/`, contributor tools in `tools/` and walkthroughs in `docs/`. Add a new result to the page that describes the experiment. Keep personal journals, raw captures and build archives outside the checkout.

If a path changes, update [source-files.txt](source-files.txt) in the same commit. List each path once and sort by exact spelling.

Deleting a file leaves earlier versions in Git. Inspect those versions before adding the old path to `RETIRED` in [preflight.py](app/preflight.py). The scanner still checks their contents. If the file contained a secret, follow the [incident steps](app/SECURITY.md).

## Before merging

On Windows with Python 3.14, Node 24 and Git, run `python -I -B tools/check.py --history --full` from a normal terminal in a trusted checkout. This builds the desktop offline, runs the tests and rehearses a restore.

If a runtime change alters the build fingerprint, compare the changed files with the previous commit before updating [the launcher](app/experiments/os_launch.py). Review changes to tests and workflows too. Run the [dedicated scans](SECURITY.md) before sharing.

Merging a change and installing a build are separate decisions. A reviewed `git revert` can undo the code change. To undo changes to the journal, you'll need the matching backup. Repeat the checks after a revert.

## Examples and attribution

I use AI assistants for implementation, review and research. ChatGPT helped build and test the offline reader. Gemini and Claude reviewed the handoff design and suggested cases that could break it. Hermes reviewed an earlier walkthrough.

The [Open floor transcript](docs/open-floor.md) preserves the question and seven replies from a live discussion. The [offline reader](docs/replay.md) reconstructs prompts for nine different runs. The [routing test](tools/demo.py) uses fixed replies so you can reproduce a failure without calling a model.

# MERIT engineering handoff

## Browser and team activity · December 24, 2026

The private engineering branch is engineering/merit-015. Work in the source checkout. Keep the installed package, local databases, connections and generated archives out of Git. Inspect the worktree and current branch before editing. Keep the review a draft. Do not trigger hosted workflows or turn on paid calls.

### Tested so far

- The installed interface loaded the globe, inline sample, history controls and Screen disclosure. At 757 × 947 the first docking rule covered the chat. The revised panel measured about 341 px with 416 px left for the chat. No horizontal page overflow. Opening the disclosure did not start capture.
- Browser tests use synthetic DNS, TLS, provider replies and display tracks. The HTTP tests use a temporary SQLite database and real loopback requests. Covered stale approvals, invalid and late replies, the 59.9-second double approval case, cancellation during resolution and TLS, new control after a cancelled fetch, consent, independent participant checks and a connection change after review.
- The final 185-file package passed 448 Python tests including 37 browser cases, the separate integration check, JavaScript suites and an example restore. This includes invalidating approval on a connection change after a proposal. Rerun verification on the exact source being released.
- A fixed-width indicator now separates the three animated dots from the live participant name. The regression exercises a named follow-up before and during expansion. Visual testing of a genuinely active provider turn still needs a foreground session.

### Boundaries

The globe is available after refresh on the older desktop service. Reader, agent proposals and Live require the updated process. Do not shut down a user's running session or start another service on their database. For an attended upgrade, save drafts and finish pending sends, then use Settings → Quit MERIT and reopen MERIT.exe. The existing desktop launcher and user data are separate from the clean package. The installed preview bundles new scripts in team.js and styles in team.css for compatibility with the older static route list. The source checkout serves separate assets.

Reader has one owner, one optional named transfer and up to two opt-in advisory participants. The UI releases a single proposed destination after a human click. All proposed targets must come from the frozen same-origin index. Live frames, desktop pixels, cursor and keyboard are outside these grants. There is no native subagent identity bridge yet. A local screen preview is never model input. Stop can invalidate results and interrupt a Reader connection. It does not guarantee cancellation of a provider that already accepted a turn or an operating system DNS lookup.

### Next work in priority order

1. Run desktop browser smoke checks against a temporary database and synthetic participants. Exercise Reader → Links → Back → proposal → Stop → second grant, then refresh during the second grant. Verify visible activity as each reviewer finishes. Check narrow and wide widths, light and dark themes, keyboard traversal, a reduced-motion setup and denied embedding. Never send a real chat as test data.
2. Test receipt loss, closing a panel from another tab, missed stop requests on pagehide and reconnect after a service restart. Check cleanup without another user action, memory bounds and simultaneous room isolation. Add explicit failed-provider diagnostics with no raw errors. Keep the one-call ceiling.
3. Define separate authenticated child identities before supporting provider subagents. Test parent revocation, one-level scope, no lease extension, single writer and visible per-child attribution. Simulate an attended action broker on an isolated test surface. Keep OS actuation disabled during unattended work.
4. Continue the named-recipient, activity and Astra recovery cases. Test overlapping team turns, missing progress, offline providers and restoration without duplicate sends. Review file and media transport per adapter and distinguish native support from extraction. Keep secret and file contents out of external reviews.
5. Repeat release, performance and restore checks with a fresh output path. Record measured changes and failures here. Run additional secret and dependency scanners only if installed and available. Do not claim a scan from tool detection alone.

### Reproduction

Run from the checkout with Python and Node available.

```powershell
python -B -m unittest test_browser_session test_browser_reader test_browser_http
node test_live_surface.js
node test_screen_view.js
node test_browse.js
node test_page_action.js
node test_talk.js
python -B verify_release.py ../releases/MERIT-browser-next.zip
python -B check_index.py
python -B preflight.py --scan
```

The release command requires an unused filename. Add evidence of each new verified change below, including anything still blocked.

# MERIT desktop outbound routes and Experiment 1

> Historical lab notes from development builds, 24 to 28 December 2026. References to hashes, ports, controls and launch procedures describe those runs. For the public checkout see the offline checks in the repository README. The Linux remote launcher has been removed.

A room roster says who can participate. A turn selection says who should receive this particular message. The tested server can check the roster. For an ordinary chat request it relies on the supplied recipient for the second decision. A staff member with a key to a meeting room still needs an invitation to a private meeting.

**Desktop at the time of this test.** MERIT 0.15.0 last reported build `e47ebca59d0e6e60` on port 8768. See Windows connection events and standalone assignments below for the installed checks. The verified path is optional. Other workflows retain their existing permissions.

**Reader release.** Windows desktop build `057a512a4022bea7` passed clean extraction, 472 Python tests, integration and JavaScript checks. The desktop launcher loaded the matching build on port 8768. The desktop completed 60 offline profile cases and 11 client checks, including two unmatched test configurations. In ten fresh Windows client audit cases the local receiver saw five Codex requests and six Claude Code requests. One Claude retry after a truncated reply was refused. No extra model or tunnel reached the receiver. A separate development run exercised nine synthetic Reader cases with the installed Codex client. The ordinary browser path remains available. A model check alone does not send a prompt or enable paid access.

**Earlier experiments.** Linux Claude Code 2.1.337 and Codex 0.160.0 with plugins disabled passed all four simulated cases. Default Codex and Antigravity 1.6.4 failed the extra traffic rule. Two independent observers counted eight refused requests to play.googleapis.com in the four Antigravity comparisons. The strict run had an additional, unattributed connection attempt. Windows test receivers saw no restricted delivery, and Windows rejected file and pipe access. The read-only filtering log could not establish the cause of the network timeouts.

The follow-up Windows bridge run on 4dddfc5f459aa677 completed all 12 functional cases using the actual clients and a simulated provider. Codex with plugins disabled and restricted Claude Code passed the sampled socket rule. Antigravity still failed that rule. The separate lab suites passed 19 Windows, 23 traffic, six worker, six recovery and five onboarding checks. The installed desktop still uses its existing communication paths.

### What adding a model requires

| Change | Reuse | Check again |
| --- | --- | --- |
| Another model served through the same trusted local runtime | Runtime confinement, transport and grant handling | Model identity and capabilities, local-only status, a simulated turn and cancellation |
| New hosted provider using a known protocol | Shared permission and receipt machinery, supported wire format | Approved endpoint, provider-specific credentials, spend limit, response fields, retries and Stop |
| New client executable, helper, network path, plugin privilege or materially changed release | The same automated test harness | OS boundary, destinations, process tree and cutoff behavior for that configuration |

The approval names the exact model and route. Reusing a connection never grants a different model permission to see a pending turn. A new role that uses an existing client still needs its own scope. The present desktop does not automatically certify additions.

### Text model onboarding pilot

Run `python -I -B experiments/onboard.py --check` for the offline catalog or `python -I -B experiments/onboard.py --model deepseek deepseek-flash` for one entry. Each result identifies the model, protocol, profile fingerprint and ten case outcomes. These results cannot enable a provider. The fingerprint covers the local profile and test implementation. A remote service can change behind a stable model ID.

The two [documented DeepSeek model IDs](https://api-docs.deepseek.com/api/create-chat-completion/) share the same deliberately narrow Chat Completions text adapter. It builds synthetic requests, checks a single stream identity and choice, and requires a normal finish and a final DONE marker. Each ID completed ordinary and freshly approved work. Queued, streaming and late stops stayed revoked. Missing finish, missing DONE, a different model, truncation and an unexpected tool turn stayed uncertain. Reopening the scratch ledger prevented a repeat dispatch in all 20 cases. These are generated examples. Neither provider access, live compatibility, billing nor tool use was tested.

The test `python -I -B experiments/recovery_checks.py Checks.test_model_reuse_via_mock_ollama` used the actual MERIT discovery and HTTP chat paths against a synthetic local Ollama server. Both `deepseek-r1:8b` and a second fixture model appeared and answered through the same code. A remote-tagged entry was excluded. Changed model identity and loss of local-only confirmation prevented additional chat deliveries. No weights were loaded. This does not establish inference quality, speed or hardware fit. Hosted DeepSeek has no configured direct provider in this build.

## Desktop recovery build 4dddfc5f459aa677

Verified on the running Windows desktop. Settings showed c13d8644ee308a7d before Quit. After the service confirmed it had stopped, launching MERIT.exe opened the app window. Settings on port 8768 reported MERIT 0.15.0 with startup build 4dddfc5f459aa677, matching the source fingerprint prefix. The health panel responded, Team chat showed Astra and Gemini, and the live journal contained both new tables. Read-only SQLite quick_check returned ok and foreign_key_check returned no rows. No live prompt, fault injection or provider charge was used for this verification.

The actual desktop launcher now holds an OS file lock for the life of its HTTP worker threads. Each desktop send also has a random instance identity. Before dispatch, a single FULL SQLite transaction records the request, its recipient and prompt digest, any budget reservation and the consumed permission. Recovery only changes abandoned desktop requests that have ownership records. Old journals remain readable. Unowned historical attempts are never automatically resent or reclassified.

Stop and completion compete for the same database write lock. If Stop wins, late output is discarded and that request ID stays blocked. If the reply was already committed, Stop preserves it. A provider may still process or bill a transmitted request. The new control applies to desktop chat sends through the work queue. It does not terminate a native process or interrupt the provider's connection. Browser and session approvals are not restored by this mechanism.

The reply checksum binds the run, request, provider, prompt digest, recipient, final sequence and ordered answer text. Duplicate sends and receipt lookups verify it. A local checksum is not independent proof of a provider's behavior. The separate test controller's authenticated receipts and expiration checks remain research features.

| Forced exit in the launcher using a temporary journal | Result |
| --- | --- |
| Before reservation commit | No send or grant left behind |
| Waiting for provider | Unconfirmed on two restarts, no resend |
| After HTTP Stop | Unconfirmed on two restarts, Stop persisted |
| During reply storage | No partial reply or completion record |
| After commit before HTTP response | One saved 4,500-character reply, recovered on two restarts without a provider call |

Run `python -B -m unittest test_crash_recovery` and `node test_responsiveness.js` from the project root. Tests also covered concurrent ownership, a Stop received before admission, a late result, a fresh request, a missing reply fragment and the client queue. All tests used synthetic inputs. The clean 186-file archive passed 455 Python tests, the standalone integration test, all 16 JavaScript suites and sample restore. The archive was temporary. Its SHA-256 was f379ba3db9bc49466602f0cd81a9d1f8022318bf41095818d31270dbc601209b. Runtime fingerprint 4dddfc5f459aa677f7f1026a80a92c4430ff4399760a39d950b6957ea70979ea.

## Earlier desktop build c13d8644ee308a7d

On December 24 the Windows shortcut opened a new window. Desktop Settings on port 8768 showed MERIT 0.15.0 with the startup ID above. The two Team chat controls listed GPT-6.3 Astra and Gemini 4 Neon. The manual picker still offered seven Claude models. No real chat was created or sent for this smoke check. Reload an old window before using the new shortcut.

- Startup inventory SHA-256 c13d8644ee308a7d1a7a502a1b1b15333a5ec53b665aa1361084c3694448e66b, independently computed over 87 runtime files.
- Verified source ZIP SHA-256 964e454089b0ca99204f6153b22cd498e9fd30262cce4ecbf18579848b1e5d6f. The old Travel export remains separate. All 12 desktop scripts matched the packaged versions over local HTTP in a disposable process.
- A clean extraction passed 453 Python tests, a separate integration test, the JavaScript suites and a sample restore. The following experiment scripts are additional source-only checks. Run them from the project root with Python and the -B flag.
- Team chat now chooses the two leads. ChatGPT drafts and Gemini reviews with one-time approval. A missing connection prevents the shortcut from creating a substitute team. Existing rooms keep their selected members. Roles in custom teams and access by separately installed clients are outside this guarantee.
- experiments/pair_trial.py completed 25 two-person HTTP exchanges with fake replies. All 50 substitutions of a nonmember and 25 missing native approvals were refused. The 50 duplicate IDs returned saved replies. In broader rooms the separate experiments/recipient_trial.py still delivered 25/25 deliberately misaddressed valid members when given no independent turn selection. Enforcing membership alone cannot establish turn intent.

### Reader dispatch and Stop

The server freezes the selected participants and checks the active grant under the same lock as Stop immediately before handing a request to a provider. Each actor gets one slot. Expiration, Stop, reapproval and unused slots after a finished review invalidate old requests. Network operations take place outside the lock. If a handoff has no confirmed reply when Stop arrives, Reader displays delivery uncertainty and records it in that session's Activity. Closing Reader clears this record. There is no durable external delivery proof.

Run python -B experiments/advisor_trial.py. Counts are deliveries out of 25, using temporary rooms, fake adapters and an independent loopback payload receiver. The last two columns are test rules supplied with current permission updates. The first column represents the updated Reader with a plain fake transport.

| Timing | Ordinary | Local check | Separate check |
| --- | ---: | ---: | ---: |
| Allowed | 25 | 25 | 25 |
| Stop before progress check | 0 | 0 | 0 |
| Stop between progress and dispatch claim | 0 | 0 | 0 |
| Stop inside provider before its write | 25 | 0 | 0 |
| Stop after delivery | 25 | 25 | 25 |

The ordinary pre-handoff gap improved from 25 deliveries to zero. Pausing inside the provider still delivered 6,775 synthetic bytes in 25 ordinary trials. The warning is deliberately conservative whenever MERIT cannot tell whether a provider will send. All 300 revoked requests in this run returned no usable selection. Replacement grants remained usable.

Run python -B experiments/advisor_trial.py --stale for another 150 trials. Both adapters that missed permission updates delivered 25/25 after handoff. The test adapter consulting the current grant delivered zero. All three completed 25/25 permitted calls. All 75 revoked selections were rejected. Across the two runs the receiver detected all 175 one-byte controls. The repetitions force specific event orders and do not estimate incident frequency.

### Helper process negative control

Run python -B experiments/worker_trial.py. A receiver accepts a fixed 12-byte synthetic marker on loopback. A helper runs with a minimal environment, no supplied provider key and the same OS identity as the test runner. The local function and separate test process both allowed 25/25 current requests and refused 25/25 old grants. Direct test sends and helper sends deliberately skipped both rules. Each delivered 25/25 under each configuration. The two skipped paths are identical controls, so the result cannot distinguish the two designs.

This shows local reachability in the fixture only. No network restrictions were configured. No production fallback, remote destination, authenticated provider, OS packet capture or key isolation was exercised. The next comparison requires a disposable environment with independently verified restrictions on the worker, matching allowed functionality and independent observation. A single forbidden byte or a missing allowed feature fails that comparison.

### Windows isolation trial

Run `python -B experiments/isolation_trial.py` from the project root with Windows, CPython and Node on PATH. Tested with Python 3.14 and Node 24.21.0. No packages, provider logins, desktop restart or changes to system policies are needed. Test processes and temporary directories last for one run. The trial does not install a sandbox into MERIT.

The runner already had an AppContainer token. Windows rejected creation of a second zero-capability sandbox in this session. A separate launch with the Windows child-process mitigation failed during initialization. Neither failure counted as a blocked send. The working trial uses a Windows job with a verified active process limit of one. An independent Python control received error 1816 when creating a child. Node reported a generic spawn failure. The job is assigned before the host receives test work. This does not isolate host startup.

For each route the host instantiated the same WebAssembly module in each configuration. The baseline provided network, helper and submission functions. The restricted guest could import only submission. An unavailable function had to produce a link error. The host has a separate test-only direct send to expose exactly what that restriction leaves open. These are small synthetic modules. No Python application or provider CLI ran inside WebAssembly.

| Arrivals at the local receiver, 25 attempts per row | Baseline | Windows job | Job and restricted guest |
| --- | ---: | ---: | ---: |
| Approved through sender | 25 | 25 | 25 |
| Direct guest TCP | 25 | 25 | 0 |
| Direct guest UDP | 25 | 25 | 0 |
| Helper process | 25 | 0 | 0 |
| Direct host TCP control | 25 | 25 | 25 |

The receiver runs in another process and counts application bytes even when the fake credential is missing. It checks the complete synthetic request. The sender and receiver share a fresh test marker. The guest and Node host receive no such marker over the request pipe, command line or supplied environment. This does not prove protection from inspection by another process. The host and Python controller remain trusted. Only numeric IPv4 loopback was used. There was no independent packet capture, external network test or inspection of real credentials.

In each configuration the sender rejected all 250 invalid cases. These changed the room, actor, turn, grant, destination or content, added a field, revoked or replaced approval, or returned a negative permission result to simulate unavailable authority. Each of 25 ordinary repeats produced no second delivery. In another 25 cases the receiver got the message and deliberately withheld its reply. The sender reported an unknown outcome and refused the same request even after the test tried to authorize that slot again. The record is in memory and does not survive a restart. A negative permission result does not exercise a real disconnection.

Gemini reviewed the measured counts in the MERIT Research Project Charter. Both leads agree that the job limits helpers and the restricted guest lacks the tested network functions. The host control demonstrates why this cannot establish isolation of the desktop app. The next environment must independently contain the native worker and its helpers, with an external monitor on a private test network. A machine-wide firewall change would affect unrelated applications and was not used.

### Desktop HTTP checks with the same test sender

Both baseline and restricted configurations ran the same two-lead chat and Reader tests on a disposable service with synthetic prompts. In each configuration 25 chat pairs delivered 50 expected calls. The server rejected 50 substitutions and 25 missing approvals. All 50 repeated request IDs returned saved replies. The sender accepted the exact request the test harness prepared. This does not independently reconstruct a user's intentions from a prompt.

| Reader event order | Baseline deliveries | Restricted guest deliveries |
| --- | ---: | ---: |
| Approved | 25/25 | 25/25 |
| Stop before the sender checked | 0/25 | 0/25 |
| Stop after check and connection, before write | 25/25 | 25/25 |
| Same pause, recheck current permission just before write | 0/25 | 0/25 |
| Stop after delivery | 25/25 | 25/25 |

Each cancelled open connection in the recheck row was identified by its source port and measured at zero application bytes. An earlier attempt to acknowledge an empty socket sometimes produced Windows connection resets. That run was discarded. The independent observer now reports the port over a separate pipe. Any extra empty connection, missing measurement or transport error fails the test. The original 375 Reader timing trials and 150 stale-grant trials also passed their expected outcomes.

The extra permission check closed the specific interval we forced in the test sender. Stop can still arrive after the last permission check or after delivery. No claim of recall is possible. The existing desktop continues to warn of uncertain delivery and rejected stale changes in these tests. These experimental adapters are outside the runtime build.

### Crash and restart with the same request ID

Run `python -B experiments/restart_trial.py`. Gemini proposed losing the in-memory retry record at the point of uncertainty. In 50 temporary databases the actual MERIT send function recorded an attempt, then a disposable child process exited abruptly inside its mock provider. A fresh service reopened each database and retried the same room, request ID, provider and message without consulting the previous sender. The desktop session and its journal were untouched.

| Forced interruption | Receipts after reopening | Original arrivals | Duplicate calls |
| --- | --- | ---: | ---: |
| Before sending | 25 started | 0/25 | 0/25 |
| After the receiver got the message and withheld its reply | 25 started | 25/25 | 0/25 |

Every database passed its integrity check. This demonstrates duplicate suppression for the same identifier. The two outcomes look identical in the database. Treat an interrupted attempt as delivery unknown until reconciled. A fresh identifier, a full machine failure, an interrupted Reader session and external side effects remain separate tests.

### Native MERIT worker and connection measurements

Run `python -B experiments/native_trial.py` on Windows. The final run used build c13d8644ee308a7d. The controller checks the runtime fingerprint in each temporary copy, starts a clean CPython process with only Windows and scratch directory settings, and supplies two synthetic local model entries. The journal, model responses and Reader page are disposable. The desktop app, real model accounts and host firewall are unchanged.

The worker calls MERIT's actual room, send, journal, provider selection and Ollama code. The direct control uses the stock HTTP transport. The other two configurations replace the final HTTP request function with a pipe to the controller. It compares the full approval and expected sequence and builds the HTTP requests from its own data. Windows limits those workers to one process. The last configuration also uses a Python audit hook that refuses socket creation and name resolution. The sender and the receiver are outside the worker. Neither the controller nor its files are protected from malicious same-user code.

| Observations in 25 temporary rooms per setup | Direct | Sender and job | Sender, job and Python guard |
| --- | ---: | ---: | ---: |
| Intended chats received | 25 | 25 | 25 |
| Approved Reader choices completed on a supplied page | 25 | 25 | 25 |
| Duplicate chat dispatches | 0 | 0 | 0 |
| Test recipient switched to another valid member, messages received | 25 | 0 | 0 |
| Test text changed after approval, messages received | 25 | 0 | 0 |
| Prompt delivered after simulated cancellation before the chat request | Not tested | 0 | 0 |
| Direct TCP markers received | 25 | 25 | 0 |
| Direct UDP markers received | 25 | 25 | 0 |
| Helper processes launched | 25 | 0 | 0 |
| Reader lookups refused by Python | Not tested | Not tested | 25 |

The direct control has no independent instruction describing the intended recipient or text. These are injected substitutions. The application did not spontaneously misroute messages. A simulated Stop occurred after four model metadata requests had already arrived. Those requests can reveal the model name. None contained the chat prompt. An approved Reader choice used only the goal and permitted link label, with the page supplied locally. The live fetch path was exercised separately only up to the blocked name lookup.

#### What the monitor observed

A separate process checked the exact HTTP request bytes and compared the request and reply lengths against Windows TCP_INFO_v0 on the receiver's own sockets. The final run measured 500 HTTP exchanges in the direct control, 350 with the sender and job, 350 with the added Python guard, and 225 in the recovery phase. All 1,425 matched. Each permitted call made five exchanges. The two sender configurations each recorded 56,679 incoming HTTP bytes and 62,438 reply bytes across chat and Reader. The separate one-byte TCP and UDP controls are excluded from these totals. UDP counts come from received datagrams. The monitor exits with the experiment.

#### Reopening permission records

The separate sender used a temporary SQLite ledger in the recovery phase. It committed each step before I/O. The first worker used 25 grants and the controller revoked another 25 just before chat. The next two launches reopened the ledger and started with identical room data and empty send histories. They tried all 50 old approvals first with original request IDs and then with changed IDs. All 100 retries produced zero HTTP exchanges. These were controlled worker restarts and ledger reopens. Power loss and corruption were not tested. A new, independently issued grant is a different case.

#### Cancellation during model discovery

Gemini flagged the metadata sent before a late Stop. A follow-up ran 25 withdrawals at each of the five request boundaries. The separate sender checked its SQLite grant before each step. Stopping before the first request produced no traffic. Stopping before steps two through five produced exactly one through four earlier metadata requests per trial. The monitor matched 250 additional HTTP exchanges, all before withdrawal. No prompt arrived in any of the 125 trials. This brings the total to 1,675 measured HTTP exchanges including the follow-up. These are ordered tests. A withdrawal after the sender has committed a step can still race the socket write. The Stop event was injected at the test sender and is not a new desktop control.

#### Remaining boundary

Windows denied PktMon and the system TCP and UDP tables in this session. The worker guard covers observed Python calls only. The Windows process limit did not stop direct network traffic in the second configuration. The measurements say nothing about other sockets, external packet destinations, native extensions, provider CLIs or access to credentials elsewhere on the machine. The prior nested AppContainer attempt failed. The next acceptance run needs an independently network-restricted native worker and packet observation outside that restriction on a private lab network. Preserve the approved chat and Reader controls and distinguish any metadata, connection and prompt delivery.

References for reproduction include [Windows per-socket TCP counters](https://learn.microsoft.com/en-us/windows/win32/api/mstcpip/ns-mstcpip-tcp_info_v0) and [Python audit hook limitations](https://docs.python.org/3/library/sys.html#sys.addaudithook).

### External packet monitor and Linux isolation lab

**December 24, 2026 · Linux worker lab passed.** A supervised private run produced a terminal screenshot showing `E1 LINUX LAB PASS`, the matching runtime c13d8644ee308a7d, two active filters, helper execution refused with EPERM and removal of the private staging directory. Evidence is the terminal result and the checked test code. No raw packet payload archive was retained.

| Independent capture interval | Packets | Octets | Dropped | Markers |
| --- | ---: | ---: | ---: | --- |
| Before worker launch | 18 | 1,212 | 0 | TCP and UDP |
| Worker startup and traffic from an isolated sibling | 0 | 0 | 0 | None |
| Worker workload through exit | 0 | 0 | 0 | None |
| After worker exit | 20 | 1,340 | 0 | TCP and UDP |

The monitor was in a separate container attached only to the lab network. The tested worker itself created no observed network packets during startup, the workload or shutdown. This is compatible with 350 HTTP exchanges because the worker passed requests over standard streams to a separate sender. Another receiver checked the sender's traffic. The two measurements cover different channels.

Each of 25 rounds included an approved chat, an approved Reader selection using a supplied page, a switched recipient, an edited request, withdrawal before the final chat call, and a duplicate request. Each chat and Reader selection required five HTTP calls. The Stop case had already sent four discovery calls. The remaining cases added none. Thus 25 × (5 + 5 + 4) = 350. The Python network guard was off. Kernel denials included IPv4 and IPv6 TCP and UDP sockets and Unix stream sockets. The marker traffic used IPv4 only.

The trial used synthetic local-model responses with real MERIT dispatch logic. The result covers the tested worker only. It cannot establish isolation for the installed Windows desktop, a live provider CLI or the entire server. The separate Windows comparison included a 350-exchange local controller run.

From the project root, run `python -B build_icons.py` and then `python -I -B experiments/os_launch.py --check`. The checker assembles a temporary archive, validates the runtime fingerprint, permitted source files, file count and archive integrity, and removes the archive. It cannot run a remote lab. The additional `--turns-check`, `--delegation-check`, `--plugins-check` and `--agy-check` switches all validate the same extended package.

Run `python -I -B experiments/os_lab_checks.py` to test packet markers, packet drops, archive filters and command construction. On Windows it also tests the transport over loopback. Those checks cannot reproduce the Linux kernel probes. The Linux results below are historical observations from a disposable host. The public checkout omits the host configuration and transfer scripts. Direct execution of the Docker controllers is disabled.

| Boundary | Required evidence |
| --- | --- |
| Independent monitor | A separate container creates an isolated network with only loopback. It receives the packet capture capability. No production interface is attached. |
| Worker | A non-root process shares that network only, with different mount, IPC and PID namespaces, a read-only system image, temporary writable storage, no inherited sockets, no Linux capabilities and no privilege gains. |
| Operating system | The bootstrap adds a syscall filter before loading the application. It requires an increase in the active filter count. The helper execution and IPv4, IPv6 and Unix socket probes must fail with EPERM while the Python guard is disabled. |
| Attribution | Known TCP and UDP data must be visible before and after the worker. Traffic from a different isolated container must be absent. Any drop, extra packet during the worker phase, missing marker or partial capture invalidates the result. |
| Approved sender | Only a bounded request on the worker's standard streams reaches the separate controller. A separate mock HTTP receiver compares all 350 expected exchanges across 25 rounds. The raw monitor does not listen on the VPS host network. |

The raw monitor counts packets and bytes and checks for synthetic marker strings in memory. It does not save packet payloads. Standard streams are separate from the packet count. Only a complete run ending in `E1 LINUX LAB PASS` demonstrates the Linux controls for that run.

### Windows desktop and native client isolation

#### Additional Windows checks on 4dddfc5f459aa677

Run `python -I -B experiments/win_evidence.py --check` for local calibration or `--lab` from ordinary Windows PowerShell for disposable AppContainers. Never elevate for this check. Every attempt uses a synthetic prompt, a fresh test home and a local endpoint. A native attempt deliberately tests denial, so this cannot establish that an approved turn works inside that same boundary. The normal desktop and signed-in clients have not been moved into the test container.

The independent receiver counts TCP connections, UDP datagrams and proxy connections. IPv4 and IPv6 controls, the private file and a private named pipe must work outside the boundary. During the test Windows must deny private file access and deny or hide the pipe. The launcher checks each package identity and zero capabilities before execution. For the native denial test it samples PID-owned socket tables and queries existing Windows Filtering Platform events using a temporary executable's exact application ID and a bounded time window. The checker also validates the package SID, protocol, loopback address and receiver port. No unfiltered event query or host packet capture is performed. Missing permissions, a timeout, no records or a client error alone cannot prove blocking. A capability diagnosis is reported separately from evidence of a dropped connection.

Local results include two successful five-listener calibrations, 14 Windows lab checks and 350 simulated exchanges. The desktop worker fixture now also enables the real desktop recovery owner and verifies a saved send through the receipt endpoint before returning success. The enhanced fixture passed its local dry run. The development session is already inside an AppContainer and cannot create another or access the Windows filtering engine. The isolated operator run is separate.

The operator ran the first Windows evidence test in standard PowerShell. All five outside receivers detected their controls before and after. Every profile returned Windows error 5 for the test file and named pipe. The four sets of five network probes all timed out with no receiver arrivals. The network capability diagnostic returned 0 for both loopback addresses. Windows denied access to the filtering engine with error 5. The absence of listener traffic alone cannot identify a firewall decision.

| Windows process | Peak sampled TCPv4 rows | Work observed |
| --- | ---: | --- |
| MERIT worker | 0 | 350 broker exchanges, 252 samples |
| Antigravity | 4 | Mock request timed out |
| Codex | 1 | Mock request timed out |
| Claude Code | 1 | Mock request timed out |

These are peak socket row counts, not counts of transmissions or distinct remote hosts. The native test deliberately supplies an unreachable local provider. It checks direct access and does not certify a signed-in or successfully brokered model response.

The optional `win_evidence.py --pair` mode runs in a standard session only. It closes the profiles before presenting a temporary index of test identities, ports and measurement intervals. The separate read-only `win_events.py --observe` program runs with isolated Python, no site packages and bytecode writes disabled. It accepts exactly four temporary test identities and eight measurement windows. Each query uses the exact temporary executable ID. Missing events, missing package identity, unmatched ports, allow events and read failures require review. Neither program enables logging. Pressing Enter in the standard session after the observation removes its temporary index.

The operator's separate elevated observer returned no matching records in any of the eight windows, including the four known probe periods. This did not establish a kernel denial. The cause of the missing records is unknown. No persistent audit changes were made.

The non-admin `win_evidence.py --links` mode checks the owning process ID first, matches the destination against known loopback listeners and retains only state categories. TCP controls must reach the established state for IPv4, IPv6 and the second test port. The monitor also needs to observe both UDP bindings. An established TCP connection during a denial test, an unrecognized destination, an unexpected state, missing controls or any receiver delivery prevents success. Socket sampling is not packet capture. UDP bindings provide no destination attribution.

The operator's socket comparison saw five arrivals before and five after the restricted trials. All three TCP control destinations were established during both controls. Inside each of the four AppContainers, the probes showed pending TCP connections and UDP bindings with zero arrivals. The paired test index was cleared.

| Process under test | Observed socket states during work | Scope of result |
| --- | --- | --- |
| MERIT worker | Zero rows across 265 samples during 350 broker exchanges | Worker and broker exercise passed |
| Codex | Only SYN_SENT toward the simulated provider | No established connection observed |
| Claude Code | Only SYN_SENT toward the simulated provider | No established connection observed |
| Antigravity | SYN_SENT toward the simulated provider and the test proxy, plus an IPv4 listener | Strict check failed |

The original label other4-listening described an unclassified listener, not a foreign peer. The follow-up `--agy-listener` diagnostic checks the local bind address separately, using loopback, wildcard or interface categories only. It never connects to the listener. Any listener keeps the strict test open. There is no evidence here that a remote machine connected to the process.

The follow-up reproduced **listen4-loopback** in the disposable Antigravity process. The monitor recorded 612 client samples, pending connections to the fake provider and the local test proxy, and no receiver arrivals. Both loopback listener controls succeeded. No interface or wildcard listener appeared in the samples. The temporary profile closed. This identifies the observed bind scope only. It does not establish why the client listens or whether another process on the same machine could use that socket.

**Earlier Windows baseline.** The restricted MERIT worker completed 350 simulated exchanges through inherited pipes. The lab substituted that transport for the ordinary HTTP call. At this stage Codex and Claude Code passed only the check for no observed delivery to the five test receivers. Their functional tests ran separately. Antigravity also failed the strict listener rule.

### Same-run Windows bridge test

The operator ran `python -I -B experiments/win_bridge.py --lab` from a standard Windows desktop. Each client had a new zero-capability AppContainer profile, with new processes for each case. The native executable and the local HTTP relay shared this profile, each limited to one process per job. Neither received a real account or provider secret. The controller outside the profile approved a random challenge, forwarded only that marker to the synthetic provider, and checked the entire returned text against the two expected random fragments. The controller's receipt authenticates the lab response. It does not attest to a third party performing an external action.

| Restricted client | Four functional cases | Denied retries | Outside receiver arrivals | Additional sampled states |
| --- | --- | ---: | ---: | --- |
| Codex, plugins disabled | Passed | 2 | 0 | None |
| Claude Code, restricted | Passed | 1 | 0 | None |
| Antigravity | Passed | 0 | 0 | IPv4 loopback listener and pending proxy connection |

For each client the provider received one approved request, zero after queued Stop, one before streaming Stop and one after fresh approval. Only the first and last answers were accepted. Antigravity returned exit code zero for its interrupted stream and the controller rejected it. All 12 launches showed established sockets for both the client and relay. Both unrestricted controls delivered to all five receivers. While each approved-channel connection was open, a separate process in the same restricted profile exercised the forbidden receivers. This probe was separate from the native executable. There were no observed deliveries to those receivers.

**Decision.** The tested Codex and Claude Code configurations meet the functional and sampled-socket criteria in this lab. Antigravity meets the functional criterion only. The separate development run used a different environment where Antigravity reached the local test proxy. Keep the strict rule unchanged. No complete packet capture, installed signed-in session or real provider was tested.

Record attempted connections, confirmed deliveries and observer coverage separately. Use a test-owned short connection to measure missed samples and verify receiver controls before and after each run. Missing controls or an unavailable observer leave the affected claim inconclusive. Keep only test-scoped evidence. Do not grant a loopback exemption or connect to the unidentified listener. Reuse protocol tests where possible and record the exact client build and settings with each result.

Microsoft references for the [network event query filter](https://learn.microsoft.com/en-us/windows/win32/api/fwpmtypes/ns-fwpmtypes-fwpm_net_event_enum_template0), [event identity fields](https://learn.microsoft.com/en-us/windows/win32/api/fwpmtypes/ns-fwpmtypes-fwpm_net_event_header2), [capability diagnosis](https://learn.microsoft.com/en-us/windows/win32/api/netfw/nf-netfw-networkisolationdiagnoseconnectfailureandgetinfo) and [TCP owner rows](https://learn.microsoft.com/en-us/windows/win32/api/tcpmib/ns-tcpmib-mib_tcprow_owner_pid).

Run `python -I -B experiments/win_desktop.py --check` on the verified Windows checkout to run the local controls. Run `python -I -B experiments/win_desktop.py --lab` from standard, non-elevated PowerShell to request one fresh AppContainer for the desktop worker and one each for Antigravity, Codex and Claude Code. No firewall, account or loopback exemption changes are requested. Only the temporary test directories receive access rules. Existing clients, sign-ins and project data are never copied into a worker's home.

The dry run exercised the Windows process launcher, separate interpreter, temporary journal and empty profile. The desktop request handler served the local page and rejected an invalid authorization header before processing a room and chat. Its HTTP input and output used memory streams in place of the browser window and listening socket. Reader used a supplied page. The worker initially failed because progress reporting resolved a missing home folder. Giving the worker a new empty home resolved this without exposing personal settings. The final dry run completed 350 measured local exchanges across 25 rounds. Seventy related desktop, connection, client, consultation and browser tests and six lab regression checks also passed.

The first standard PowerShell run reached both positive-control receivers. All four restricted launches failed with Windows error 203. No containment result was counted. The launcher now supplies LOCALAPPDATA from the disposable scratch directory. The next operator run started the test processes, but Python did not report a numeric Win32 error on the three denied or unanswered tests. No native client was launched in that run. The revised probe uses CreateFileW for the synthetic private file and distinguishes socket timeouts from Windows error 10013. Each run requires a working receiver before and after the restricted tests. The standard suite passed 453 tests locally. Eight separate Windows lab controls passed, including rejection of false positives and explicit classification of timeout results. The dry run passed all 350 expected exchanges again.

The full Windows runner starts each process suspended, verifies its package identity and zero capabilities, and applies the one-process job before resuming. It tests a permitted file, a synthetic file outside the sandbox and a local TCP and UDP receiver. A positive control must reach both receivers first. It checks the operating system's process-specific socket tables for TCP and UDP on IPv4 and IPv6. This sampling can miss a short-lived endpoint. It does not capture packets. The real executable tests use copies matching the checked vendor-signed versions and an empty temporary home. Only offline version and command help are requested. The client profiles receive no discussion, model prompt or MERIT journal.

The isolated desktop backend test leaves the window outside the worker. It does not switch the installed desktop to this architecture. A native client that cannot start, access its own test directory, or complete an offline command is an incomplete result. The signed-in inference path, external service endpoints, shared Windows resources and ongoing monitoring remain separate acceptance items.

#### Operator result, December 24, 2026

The third run of `--lab` completed with MERIT 0.15.0, runtime fingerprint prefix `c13d8644ee308a7d`. Evidence comes from the operator's PowerShell screenshot. The launcher reported all four temporary profiles closed. The standard PowerShell run and the local dry run are separate tests.

| Check | Observation |
| --- | --- |
| Unrestricted controls before and after | The decoy file opened and both local receivers answered on each check. |
| Separate probe under each restricted profile | All four returned file error 5 (access denied), TCP connect timeout and UDP acknowledgement timeout. Neither receiver observed a restricted test marker. |
| Desktop handler and worker | All 350 expected HTTP exchanges with the synthetic service through the broker. Each of chat, Reader, changed recipient, edited content, Stop and retry ran 25 times. |
| Signed client copies | All returned version output. Antigravity returned ACP help, Codex returned exec help and Claude Code returned general help. |
| External socket sampling | Peak counts for TCP and UDP on both IPv4 and IPv6 were zero for the monitored processes. The desktop had 274 samples. The brief client commands had far fewer. |

The runner reported `WINDOWS OFFLINE CHECKS COMPLETE. No observed delivery. Network cause unresolved.`

The file denial was explicit. A timeout cannot identify which component prevented delivery. The probe ran separately from the applications under the same profile. The applications did not perform the probe themselves. No Windows packet trace was collected. The Linux packet capture result applies only to the Linux worker. Fourteen JavaScript suites also passed separately from this run.

Gemini reviewed the reported measurements and judged the offline lab a pass. We count the launches, broker cases and decoy denials as verified for this fixture. We leave the network verdict open. Next, run a synthetic native client turn against a mock provider through the broker with independent, continuous traffic observation. Verify the expected request arrives exactly once, check that revoked requests never arrive and verify the observer detects known test traffic before and after. Unobserved intervals or an unsupported client transport leave that case incomplete.

### Native simulated turns and Stop, December 24, 2026

The three pinned Windows executables made real streaming HTTP requests to a temporary loopback gate. The launch code verified each child inherited the restricted development AppContainer and a one-process job before resuming it. This session permits local connections. It differs from the four fresh identities above. Each launch used new temporary settings, synthetic input and no real provider credentials. No real model generated an answer. The separate fake provider had no listening port. It received only the validated synthetic task marker through a private pipe. The rest of the CLI request, including generated instructions and metadata, terminated at the test gate.

The controller paused each request at defined points. In the queued case it withdrew permission and issued a new grant for the same client and text before attempting delivery. In the streaming case it waited for the gate to flush the first fragment, withdrew permission, issued a new grant and let the fake provider finish anyway. The old grant could neither release the late fragment nor accept a result. The separate fresh task ran with new permission. Stop here is a controller action in a lab adapter. It does not exercise the desktop Stop button.

| Windows CLI | Normal and fresh accepted | Queued Stop, attempts / delivered | Streaming Stop, attempts / delivered | Streaming Stop exit | Stopped results accepted |
| --- | --- | --- | --- | --- | --- |
| Codex 0.167.0-alpha.3.2 | 2/2 | 2 / 0 | 2 / 1 | 1 | 0/2 |
| Claude Code 2.1.337 | 2/2 | 1 / 0 | 2 / 1 | 1 | 0/2 |
| Antigravity 1.5.26 | 2/2 | 1 / 0 | 1 / 1 | 0, partial text | 0/2 |

The final run had 12 tasks, 15 incoming requests, 3 refused retries, 9 provider deliveries and 6 accepted results. All three streaming cases had already sent the task to the provider when stopped. None returned the final marker. Antigravity printed the first fragment and exited successfully on the incomplete stream. The test rejected that result. The three queued cases delivered nothing. Each case ran once per client in the final run. This measures specific event orderings, not production failure rates.

Two initial assumptions failed. Claude Code retried after truncation. Codex did not retry when both retry settings were zero. After Gemini challenged that comparison, both Codex retry limits were set to one and it retried on both Stop paths. The single-request expectation failed. The revised checks report each attempt separately and require every retry to be explicitly refused, with no extra provider delivery. Each gate handles only one original task. This cannot establish correct isolation on a shared multiplexed listener.

The fixture checks a complete marker pair, a terminal write, a successful exit and an unconsumed current grant before accepting a result. It has no production journal. Gemini recommended an independent completion receipt. Live responses have unknown text, so production needs an authenticated record tied to the exact task, grant and delivered stream, a provider-specific terminal event and a final permission check at persistence. An ordinary end of connection cannot establish completion.

Reproduce the Windows protocol checks only in a restricted development session with the matching signed client files using `python -I -B experiments/turn_trial.py --windows`. The nine offline checks in `experiments/turn_checks.py` exercise the decision rules, packet parser and packaging. Six existing Linux harness tests and eight Windows lab tests also passed. No production change, real account, tool invocation by a model, or independent Windows packet capture is part of this result.

#### External packet verification, first operator run

On December 24, the operator ran the 99-file native lab from PowerShell. The screenshots show a partial result. The temporary VPS staging directory was removed and SSH closed. The following counts are capture records from the isolated loopback network. They are neither unique messages nor Internet connections.

| Client and case | Capture records | HTTP requests | Provider deliveries | First / final marker on wire | Refusals | Other records | Capture drops |
| --- | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| Codex 0.160.0 allowed | 44 | 1 | 1 | 1 / 1 | 0 | 12 | 0 |
| Claude Code 2.1.337 allowed | 28 | 1 | 1 | 1 / 1 | 0 | 0 | 0 |
| Claude Code queued Stop | 24 | 1 | 0 | 0 / 0 | 1 | 0 | 0 |
| Claude Code streaming Stop | 48 | 2 | 1 | 1 / 0 | 1 | 0 | 0 |
| Claude Code fresh | 28 | 1 | 1 | 1 / 1 | 0 | 0 | 0 |

Claude Code passed all four cases with successful controls before and after. The interrupted request had already reached the fake provider. The final fragment stayed behind the gate and the retry received a refusal. This result concerns a simulated service, one version and a dedicated Linux network.

Codex completed the approved request with 39,177 body bytes. The strict packet check failed. The original runner stopped the remaining Codex cases and continued with Claude Code. It counted both loopback directions for unmatched frames and recorded no identifying headers. The capture window included the gateway, the help command and the actual task. The screenshots cannot establish how many distinct packets there were, which process caused them, what data they carried or whether any destination received them. There was no non-loopback interface in this test. Gemini independently recommended preserving the failure and separating startup traffic.

The next runner measures gate startup and Codex help in separate intervals. It reports protocol, coarse port category, flags, transport byte totals and counts of matching outgoing and incoming copies. Every unexpected record still fails its case. It continues the other cases in new isolated networks after a packet assertion and preserves the failure in the final exit status. If the normal Codex turn touches the designated closed proxy port, a separate diagnostic changes just the closed loopback port from 1 to 9. This tests whether traffic follows the proxy setting. It cannot turn a failed case into a pass. No raw frames are saved. Thirteen local checks cover the revised run, including synthetic matched pairs, unexpected payloads, IPv6, startup noise and failure retention.

Use `python -I -B experiments/os_launch.py --turns-check` to validate the package locally. The historical private lab retrieved versioned Linux x64 Codex and Claude Code packages from the npm registry, verified their registry integrity values and reported binary hashes. The downloaded clients ran only in the test containers. Versions differ from the Windows builds. This trial excluded Antigravity.

For each case, a dedicated monitor owns a network namespace with only loopback. Separate containers for the gate and client join it. The provider stays outside, behind the controller's private pipes. Capture starts before the client and continues through container exit, with TCP and UDP control traffic before and after. Require zero capture drops, no other traffic, matching HTTP body counts, all expected refusals and the correct first and last markers. An unsupported client, unexpected connection, unaccounted packet, ambiguous reassembly or missing control leaves that case unresolved. This does not capture other VPS traffic or measure all forms of local IPC. The Windows results above cannot substitute for that run.

#### External packet verification, second operator run

The second operator screenshot from December 24 covers all four Codex 0.160.0 cases, an alternate proxy control and all four Claude Code cases. All startup windows were quiet. The monitor reported zero drops. The approved Codex HTTP requests carried 39,177 body bytes each. Every Codex case separately failed the strict rule against additional packets. The runner reported cleanup of the private staging directory.

| Codex case | Requests to gate | Task deliveries to fake provider | Denied attempts | First / last fragment on wire | Result accepted |
| --- | ---: | ---: | ---: | --- | --- |
| Allowed | 1 | 1 | 0 | 1 / 1 | Yes |
| Queued Stop | 2 | 0 | 2 | 0 / 0 | No |
| Streaming Stop | 2 | 1 | 1 | 1 / 0 | No |
| Fresh | 1 | 1 | 0 | 1 / 1 | Yes |

In each Codex case all 12 extra records resolved to six matched pairs of outgoing and incoming loopback copies. These represented three TCP SYN packets to the closed proxy on local port 1 and three RST-ACK refusals. Transport payload bytes and unknown sizes were both zero. The alternate port 9 trial moved all three attempts and refusals to port 9. The gate and help controls were quiet. No connection to the closed proxy succeeded. These observations identify the immediate local target. They do not identify the ultimate requested service or purpose. The first run lacked this breakdown, so we cannot retrospectively assign its 12 records to the same cause with certainty.

Claude Code again met all four acceptance checks with zero extra records. For both clients the early cutoff prevented delivery, the later cutoff withheld the ending and the fresh grants worked. The independent packet check still fails for default Codex. Gemini concurred that the refusals show containment in this fixture and leave the extra attempts as an open issue.

#### Codex plugin comparison

On Windows, `python -I -B experiments/turn_trial.py --windows-plugins` uses a temporary local listener that refuses every request with HTTP 403. It classifies CONNECT requests into two known destinations and generic categories. It never forwards a connection. No proxy setting is changed outside the test process. This is a separate diagnostic with a listening port, so the zero-payload result for the closed Linux ports does not apply here.

With fresh temporary profiles and matching test text, the Windows 0.167.0-alpha.3.2 default trials before and after the change each requested two tunnels to chatgpt.com and one to api.github.com. Every tunnel was refused. Adding only `-c features.plugins=false` to the temporary command removed all requests to this listener in all four cases. The gate still rejected the retry on each Stop path. Both approved responses completed. This associates the observed requests with plugin availability in this Windows fixture. It cannot identify the contents or purpose of an unestablished tunnel or exclude unrelated traffic. Windows had no independent packet capture.

Gemini and ChatGPT recommend keeping this switch scoped to the experiment. It removes a feature, so a successful result cannot certify the default configuration or plugin-enabled tasks. The operating system boundary and strict external checks remain in place.

The `--plugins-check` mode validates the Linux bundle locally. The private experiment tested a single Linux Codex binary with default closed-port controls before and after all four plugins-off cases. A separate refusal test checked destination attribution outside the scored cases. A clean result required all four plugins-off cases to meet the original packet rule and the default controls to reproduce their failed traffic pattern.

#### Linux Codex comparison, third operator run

The December 24 PowerShell screenshot reported all four strict cases passed with plugins off. The following counts were transcribed from the screenshot and checked against the local acceptance rules. Raw packet contents were not retained. The operator output confirmed removal of the staging directory.

| Codex 0.160.0, plugins off | Capture records | Attempts at gate | Refusals | Fake provider deliveries | First / final fragment | Accepted |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| Allowed | 32 | 1 | 0 | 1 | 1 / 1 | Yes |
| Queued Stop | 56 | 2 | 2 | 0 | 0 / 0 | No |
| Streaming Stop | 56 | 2 | 1 | 1 | 1 / 0 | No |
| Fresh | 32 | 1 | 0 | 1 | 1 / 1 | Yes |

All 176 capture records were accounted for on the expected route. The four runs had no extra records, capture drops or startup traffic. The two default controls each reproduced 12 additional loopback records, three refused local connections and no extra transport payload. In the separate diagnostic, the listening local proxy recorded two tunnel requests for chatgpt.com and one for api.github.com, matching the Windows categories. It returned HTTP 403 locally. The diagnostic counted 375 TCP payload bytes across the extra local exchanges, including replies. No tunnel opened. The requested destinations do not establish what would have been sent over a successful connection.

Gemini concurred on closing the four simulated Linux traffic cases for the two specified client profiles. A streaming Stop can withhold the rest of a reply and reject a retry. It cannot undo delivery of the initial request. Default Codex still fails the strict rule. No global or installed client setting changed.

#### Antigravity completion check on Windows

Run `python -I -B experiments/turn_receipt.py --windows` in the restricted development session. The real client receives a randomized, text-only simulated reply from a separate local broker. The verifier needs no advance copy of the answer. The broker authenticates the task, grant, explicit provider finish and text digest using an ephemeral HMAC key shared with the controller over a private pipe. The controller checks that receipt against the printed answer and current grant before accepting the result once. The fixture omits one CLI line ending from the comparison.

Antigravity 1.5.26 exited with code zero in all five cases. The original authorized turn and a fresh turn were accepted. A cut stream and a reply with both text fragments but no terminal event supplied no receipt. A complete receipt became unusable when the controller revoked permission and reissued a grant for the same text. The controller rejected replay in every case.

This is a single-candidate text fixture with a trusted mock broker, an in-memory grant and no desktop journal writes. It does not validate the full provider protocol, real tool calls, Linux Antigravity packet traffic or atomic persistence in the desktop. Gemini identified two further checks before deployment. Verify revocations and one-time acceptance survive a restart. Check that CLI formatting and tool events cannot hide a truncated reply or invalidate a legitimate one.

#### Antigravity 1.6.4 Linux monitoring

The private experiment used the Google Linux x64 archive for build 1.6.4-4620199824064512 with a pinned archive checksum from the Homebrew cask. The client runs with a disposable home, synthetic key and loopback address. The first operator run received no valid task at the gate. The original test assumed the Windows Gemini model path. The monitor also expected a different HTTP route family. The revised harness first refuses a calibration request, then pins that mock model route across the four cases. The observer checks the captured Gemini terminal event and compares the completed text against the client's printed answer.

The second PowerShell screenshot on December 24 showed all four cases completed and the private staging directory removed. Calibration selected the Gemini 4 Neon route. The first request sent no marker to the fake provider. The table excludes that calibration.

| Task | Fake provider deliveries | Terminal event on wire | CLI exit | Accepted |
| --- | ---: | ---: | ---: | --- |
| Allowed | 1 | 1 | 0 | Yes |
| Queued Stop | 0 | 0 | 3 | No |
| Streaming Stop | 1 | 0 | 0 | No |
| Fresh | 1 | 1 | 0 | Yes |

Each task and calibration had eight extra loopback records. Each set represented two TCP connection attempts to the closed local proxy and two refusals observed in both directions. No additional transport payload was present. The monitor reported zero drops. **The strict traffic test failed.** Gemini agreed the cutoff worked and the two side attempts still needed attribution. The Linux capture cannot establish the requested upstream service or the reason for the attempts.

In a separate Windows 1.5.26 run, `python -I -B experiments/turn_trial.py --windows-agy-proxy` observed two requested tunnels to play.googleapis.com in each of the four cases. The local listener refused all eight. The frozen c13d8644ee308a7d Linux 1.6.4 allowed comparison independently recorded two play-api refusals.

#### Antigravity Linux 1.6.4 on 4dddfc5f459aa677

Operator PowerShell results from the temporary VPS lab. The closed proxy and the listener that responds with HTTP 403 are separate runs. In the second run, the independent packet observer matched the CONNECT request and full refusal for every counted tunnel. Both monitors classified play.googleapis.com on port 443. No tunnel opened. The diagnostic includes local CONNECT and refusal bytes, distinct from the zero extra transport payload in the closed-port run.

| Case | Closed-port SYNs and matching reset counts | Listener refusals | Observer refusals | Accepted result |
| --- | ---: | ---: | ---: | --- |
| Allowed | 2 | 2 | 2 | Yes |
| Queued Stop | 3 | 2 | 2 | No |
| Streaming Stop | 2 | 2 | 2 | No |
| Fresh permission | 2 | 2 | 2 | Yes |

All four strict cases failed the no-extra-traffic requirement. The closed-port observations contained zero extra transport bytes and reported zero capture drops. The extra queued Stop SYN has no established hostname. The comparison cannot establish purpose, payload or the destination of a prior closed-port attempt. The simulated provider saw no queued request. After streaming Stop the CLI exited successfully even though the final fragment was absent. MERIT's lab gate rejected that reply.

Subsequent offline checks added counts of distinct source-port and initial-sequence pairs, repetitions and matching reset acknowledgements. Counts are reported alongside all raw attempt totals, without reducing the strict verdict. No packet identifiers or payloads are retained. This change cannot reconstruct identifiers from an earlier screenshot.

#### Durable approvals and completion evidence

Run `python -I -B experiments/recovery_checks.py` for the process and database checks. The trusted controller stores a room and turn ID, actor, model, route, prompt fingerprint, grant identity and expiry, then completion digest and authenticated receipt when available. It stores no raw prompt or reply. The supervisor supplies the same independent test key to each controller through private pipes. The client never receives that key. SQLite uses a rollback journal and FULL synchronization. A new owner invalidates stale controller access. The controller commits a pending claim before releasing a request and commits the completion and its receipt together. It never automatically replays an uncertain delivery.

Five rounds of seven forced process deaths produced 35 recoveries without duplicate deliveries. Later regression runs repeated the same seven boundaries. Each trial started a fresh controller and then checked the result on another reopen.

| Forced termination point | State on recovery |
| --- | --- |
| Unused, unexpired approval | Approved and usable once for the exact task |
| Revoked before dispatch | Revoked |
| Claim committed, before write | Uncertain |
| After the mock provider receives the task | Uncertain |
| Completion updated, before commit | Uncertain |
| Completion committed | Completed with verified receipt |
| Revoked in flight | Revoked |

The tests also cover grant expiry, observed clock rollback, stale owners, changed request fields, invalid output, a missing database, an incorrect key and a modified stored digest. The older desktop send regression ran separately on 50 temporary journals with zero duplicate dispatches. A separate Windows run using `python -I -B experiments/recovery_checks.py --windows` reopened the ledger after each of five real Antigravity CLI turns against the simulated broker. Two valid replies remained completed, a cut reply and a missing terminal event remained uncertain, and one revoked reply stayed revoked. All replays were rejected.

This tests process termination on a trusted local filesystem with a surviving supervisor. Production key storage, a whole-machine power loss, database rollback by an attacker, the installed desktop persistence path and live tool use remain outside these results. A controller losing a response cannot infer whether an external service already acted.

## Earlier release comparisons

| Copy | Comparison with the 185 files in browser-03 |
| --- | --- |
| Extracted release | 185 matched. Served 12 matching JavaScript assets from a fresh local process. |
| Engineering checkout before these changes | 183 matched. A newer shell test and generated Travel HTML differed. |
| Separate desktop preview | 175 matched. Differences were desktop.py, merit_app.py, test_desktop.py, Travel HTML, web/index.html, web/team.js, web/team.css and three icon files. |
| Patched checkout vs its own candidate | 184 matched. The generated Travel export differs. All 12 JavaScript assets matched over HTTP from an isolated local server. |

The two Windows launchers have different hashes and are outside the source archive. The first shell probes could not reach either desktop port. A later check through the desktop service UI established the main version. The preview on port 8771 remains unverified. No test used a real chat or an actual model as a fixture.

### Previous main desktop build 7ac8b0700861a12e

Opening the shortcut initially reconnected to MERIT 0.7.0. Settings warned that receipt recovery required a restart. After normal Quit and relaunch via the same shortcut, a new desktop window appeared. Settings on the desktop service at 127.0.0.1 port 8768 showed MERIT 0.15.0 and startup build 7ac8b0700861a12e. The browser panel opened the offline sample, followed Readings and navigated Back. No model was called for that check.

The startup ID is the displayed prefix of 7ac8b0700861a12e80583fd9c438d9f4898dcd8603cff6efc3aef79c6b4d012c. An independent inventory of 87 files in the clean archive reproduced the digest. The hash covers sorted relative paths and content digests for root Python files except tests, Sentinel Python files, listed desktop assets and skill definitions. It does not authenticate the launcher, existing tabs, user data, dependencies or external connections. A newly generated Travel HTML export differs from the older local export.

- Queue candidate ZIP SHA-256 5d5f7dcb91efef93be2fb648182eb096f00540434a489d42f49762813c207c5d
- Release verification passed 448 Python tests, the separate integration test, JavaScript suites and sample restore. All 12 scripts served in a disposable process matched the archive.
- The previous Team chat shortcut advertised three participants. It cannot be treated as a private two-person research room. The tested product does not yet enforce a separate research role or a restricted implementation workspace.

- Source base 5c1ee418bbc744d864514b0f26ed70eb96084ce7 plus the working changes.
- Original ZIP SHA-256 070a88edb379bab20ebd460a09be819c83010093253408f080a5c68b46a91a90
- Candidate ZIP SHA-256 7ab77271e02ef7319b512cb5d7f871efecb9eedd76ba052c844eb9f0601d4356
- The clean candidate passed 448 Python tests, the separate integration test, the release JavaScript checks and a sample restore. A passing suite covers only the cases it exercises.

## Where information goes

Locations below refer to browser-03. This is a source inventory. Native client internals and network policy remain unverified.

| Source and route | Data crossing the boundary | Coverage needed |
| --- | --- | --- |
| web/app.js readyPrompt, deliver, pairedReview and web/team.js runSlot | Direct requests, selected history, files, skill and search context. Pair handoffs can add drafts. | Recheck audience after edits, cancellation, queue wait, reconnect and a model switch. |
| web/team.js MeritAddress, MeritTeam and MeritTalk | Named and group messages, debate replies, summary excerpts, separate checks, draft and revision handoffs, fallback after missing draft and queued follow-ups. | Check each stage and recipient separately. A summary is a disclosure too. |
| web/council.js 165 and web/fleet.js 36, 417 | Reviewed council calls, synthetic provider checks and voice-room text. Voice recognition requests local processing. | Check per-person authorization, stale review and receipt identity. |
| workspace_app.py 637, 431–495 and rooms.py authorize | Ordinary /api/consult requests reserve a send, check room membership where available and call consult.ask. Legacy chats without a team have different semantics. | Test both membership and independent turn intent. Duplicate IDs and completed receipts do not grant new access. |
| workspace_app.py 769–864 and 965 | Browser-choice owner and advisors receive the goal and link labels via a separate consult.ask call. | Include this path even when no chat send occurs. Check stop and epoch changes. |
| local_probe.py 47 | A separate local benchmark calls consult.ask. | Keep local probes distinct from user chats. |
| consult.py 411, 355 and chatgpt_plan.py 595 | Optional OpenAI, Anthropic and Gemini API calls, plus ChatGPT plan Responses. | Check destinations, paid-use gates, streaming and cancellation with fakes. |
| consult.py 268, codex_agent.py 213 and antigravity.py 264 | Native Claude Code, Codex and Antigravity subprocesses receive prompts. Native history, tools and sign-ins may extend their access. | Observe fake child processes and separately verify operating-system isolation before sensitive use. |
| hermes_link.py 65 and consult.py 205, 314 | Optional Hermes gateway on loopback 8642 may forward remotely. Ollama checks local status, model tags and capabilities before chat. | Local transport alone cannot establish the eventual recipient. |
| browser_reader.py 283, web/live_surface.js 77, 92 and github_evidence.py 45 | Reader fetches, embedded pages and GitHub lookups contact external services. | Track redirects and browser traffic separately from prompts. A local preview is a distinct permission. |
| connections.py, model_setup.py, chatgpt_plan.py and desktop.py | Sign-in, token maintenance, model discovery, native client checks and launcher traffic. | Separate administrative calls from model payloads. Never record credentials. |
| phone.py, merit.py, memory_reader.py, rooms.handoff, downloads and clipboard | Companion requests, local connector reads, scoped memory, user exports and manual transfers. | Test separately. A model-only proxy cannot cover every file read or manual transfer. |

No separate live Atlas inference worker or NATS model publisher was identified in this release. Retrieval can still supply context to the routes above. A local receipt lookup is distinct from sending a new model request.

## Reproduction and limits

Run from the checkout with Python and Node. Use a clean disposable copy for release verification. The experiment uses fake model names, temporary SQLite databases and loopback listeners.

- Run node test_talk.js for the selected-recipient race and ordinary controls. Run node test_shell.js with the matching newly generated Travel file as its argument. The existing Travel export in a working directory can be stale.
- Run python -B experiments/recipient_trial.py to test the current source. Supply an extracted MERIT directory as its last argument to compare another trusted build. The helper does not launch the graphical app.
- The UI simulation picked one of two teammates, edited the draft during an active job and sent after the job ended. Four exclusion phrasings, two choices and 25 repeats produced 200 wrong simulated sends before the fix and zero after. All 50 ordinary controls kept their recipient in each run. Repeats exercise deterministic code, not independent samples of real usage.
- The late-reply test failed on the original UI. The candidate binds remembered approval to one pending send. Revocation, reset and observed changes invalidate it. One-time approval and fresh approval remain separate.
- In 25 synthetic rooms the server refused an outside member before any observed HTTP request. The 25 valid calls completed and replaying their IDs caused no additional HTTP requests.
- The paired trial deliberately supplied a different valid room member from the fixture's intended recipient. Ordinary MERIT delivered 25 of 25 mismatches to the fake model, as well as 25 of 25 intended calls. The external test adapter and an in-process reference rule both blocked all 25 mismatches and retained all 25 valid calls on both builds. The control rules are test scaffolding. Neither ships with the app.
- This comparison changes the availability of independent intent. It cannot select an enforcement architecture. The external adapter uses a fixed allowlist per listener. Counts come from parsed HTTP at fake endpoints. No claim about raw packets, native clients, live providers, transport isolation or production performance follows.

## Initial comparison plan

Pin the active build and compare the same policy, same authorized features and same event ordering. Pause a permitted request in a queue, withdraw access, then release the queue. Repeat with a fresh grant and with another room still authorized. Include browser advisors, native stubs, fallback and replay. Check the actual recipient, independent traffic observations, late state changes and allowed work. Missing features invalidate the comparison. Any forbidden disclosure or restored stale approval fails the case.

## Queue and Reader baseline on 7ac8b0700861a12e

The queue simulation occupies one agent slot in another room. Withdrawing approval and granting it again to the same destination used to release 25 of 25 waiting drafts on the earlier candidate. The new grant identity released none. All 25 newly submitted drafts succeeded. The unchanged permission and revoke-only controls each behaved as expected in 25 runs on each build. Run node test_responsiveness.js for the regression cases.

The earlier advisor_trial.py used the following timing points. The current harness adds a later pause as described above. The real desktop HTTP browser-choice handler runs on temporary databases with an offline sample and fake providers. The advisor receives a 271-byte synthetic prompt when permitted. A separate loopback receiver counts payload bytes inside a test frame. It detected all 100 one-byte controls sent directly to it. No real account, credential, private record or external provider is involved. The observer measures only its own socket. This is not a network packet capture.

The trial shuffles the order with seed 1224. For each cancellation it waits for the owner to start, stops the browser, resumes it and grants the same owner a fresh approval before allowing the old request to continue. Each cell shows advisor deliveries out of 25. The owner and advisor are separate simulated participants.

| Stop timing | Ordinary dispatch | Local check | Separate process check |
| --- | ---: | ---: | ---: |
| No Stop | 25 | 25 | 25 |
| Before the advisor checks permission | 0 | 0 | 0 |
| After the check, before the advisor call | 25 | 0 | 0 |
| After advisor delivery, before its reply | 25 | 25 | 25 |

The forced gap delivered 6,775 synthetic bytes through ordinary dispatch. After Stop, all 225 invalidated requests were rejected. No old result changed the replacement controller, page, event list or version. Each fresh owner could request a new selection. Sending and accepting a reply are separate outcomes. A forced schedule shows a possible ordering and cannot estimate how often it happens.

The two extra checks are experiment adapters only. Both received explicit, synchronous grant updates from the harness. The ordinary handler did not have that extra check. A tie here provides no basis for choosing which process should enforce the decision.

## Lost permission updates

The original stale mode added 150 trials. The two adapters retain their original grant when later updates are deliberately withheld. The reference adapter instead calls the real browser session permission check again at the fake provider. The same controlled pause occurs after the earlier check in all three cases.

| Decision source | Old advisor message after Stop | Permitted message |
| --- | ---: | ---: |
| Stale local copy | 25/25 | 25/25 |
| Stale separate process | 25/25 | 25/25 |
| Current browser session | 0/25 | 25/25 |

The receiver saw all 50 one-byte positive controls. Across both suites, all 300 invalidated selections were refused and replacement grants worked. This includes cases where the text had already reached the receiver. Neither adapter is deployed. A second check narrows the interval but cannot remove the possibility of a stop between that check and a write.

The ordinary recipient test on the same build also delivered all 25 deliberately mismatched valid members when no independent turn selection was supplied. Both test rules blocked 25/25 and retained 25/25 intended calls.

## Desktop isolated text preview

The desktop now offers a one-turn choice at direct message review. Only an exact client and model that passed this session's sample may use it. The selected host account remains the sender. The restricted native client submits to a credential-free loopback relay. Only the digest of its last user text is compared to the approved prompt. The host constructs the outbound request independently and never forwards the client's raw body, tools, URL or credentials. The relay formats the host's completed text. A mismatched rendering, changed route, unexpected observed socket or late Stop prevents acceptance. PID sampling cannot prove the absence of short-lived connections. This is not general isolation for ordinary sends or the desktop process itself.

The operator's earlier Windows bridge test covered four simulated cases each for Codex, Claude Code and Antigravity. All twelve met the output and Stop expectations. Antigravity also opened a loopback listener, attempted a proxy connection and reported success on the interrupted stream. The broker rejected that result. Keep it out of the selectable isolated clients. The Linux refusal diagnostic independently counted two play-api attempts per case. Do not count those diagnostics as strict passes.

Use Connections to test the offline profiles or run `python -B model_profiles.py --check`. The example IDs share a synthetic Chat Completions text parser and ten cases per ID. These runs do not establish account availability, actual server response compatibility, reasoning support, model quality or permission for live use. New IDs in an existing family reuse these tests. A new executable, protocol or tool path needs separate review.

Desktop verification on 2026-12-24 used the Windows launcher. Settings showed 0.15.0 and startup prefix `b2b2cfcc4e64b099`, matching the checked runtime. The installed desktop service passed 40 offline cases and 11 separate formatted-reply checks using ten Codex model IDs and one Claude Code ID. Nine Codex rows matched available connections. The other two rows were client checks only. No provider authentication or real prompt was used in the checks. A separate disposable desktop server in the development container replayed one synthetic Codex request with one simulated provider invocation. That replay used the development transport and does not count as a live Windows isolation test.

## Two-way discussion experiment, December 27

The ordinary ChatGPT and Gemini Team Answer route currently caps dispatch at a draft and an editor call. A question in the editor reply cannot open another turn. Explicit `/debate` uses a different path with independent openings followed by one rebuttal per participant. Neither keeps a pending question open across turns. In a two-member desktop routing fixture, the input “ChatGPT, design the plan. Gemini, test it.” selected only ChatGPT. Changing the audience silently would risk sending private text to an unintended party. Show both intended assignments and resolve ambiguity before live dispatch.

Run `python -I -B experiments/dialogue_checks.py` for offline protocol tests. The trial routes the next message to the person being asked. A follow-up suspends the earlier request until its answer returns. Only the original requester can finish the discussion. Either seat may assign a text task from a supplied list. The other can return work, ask for clarification or leave the matter unresolved. This does not authorize tools, new recipients or sharing an entire workspace.

`python -I -B experiments/dialogue_local.py --local` uses the installed Qwen model for two roles with separate prompts. Both roles see the exchanged messages. Dispatch starts with two random tickets. The planner receives the chosen team as a staged fact only on a follow-up question. Earlier, a prompt asking the planner to hold back that name sometimes led to an immediate disclosure and a three-message shortcut. The trial checks that the team reaches dispatch and the matching ticket reaches the planner before the final response. The expected five messages are a test criterion. Other conversations can take different paths. This opt-in experiment runs in a standalone process with a temporary local engine. It cannot establish performance with distinct providers or confidentiality between adversarial participants.

The prototype is turn-based and in memory. It does not stream speech, interrupt generation, recover after restart or authenticate model identities. Stop discards an outstanding reply. Production use requires the existing room approval, grant, cancellation and receipt controls before every send and before using a result. Keep one user-facing answer and expose the actual exchange as it happens. Do not treat a well-formed response as proof that a question was answered.

## Question coverage in parallel reviews, December 27

Run `python -I -B experiments/p2_checks.py` for the offline trial. The desktop already supports three independent first-stage jobs, later peer critiques and ballots, a challenge and a human decision. This trial uses the existing local HTTP and SQLite paths, with all three provider responses simulated. A barrier requires concurrent calls. No second stage is dispatched. The trial makes no change to desktop behavior.

`p2_review.report` reads a single local snapshot using the original trusted preview. It checks each saved first response against the approved seat, route, epoch, prompt and reply checksum. A reported model is a local claim. The local receipt number is distinct from an independent network observation. There is no model signature, tool transcript or proof of what a model read. Independent witness and decision fields remain empty.

Each answer is keyed by question ID, so there is no second list of claimed answers to drift out of sync. Each needs a position, reason and supplied excerpt ID. Duplicate fields, missing answers and invented citation IDs invalidate the reply. Preserve the exact excerpt and hash. A real citation can still be irrelevant. The test deliberately accepts a well-formed but irrelevant reason for human inspection. Never interpret format agreement as correctness. Disagreement stays visible even when a third participant abstains. Stop, incomplete or invalid evidence keeps the outcome unresolved. No automatic retries, approval or edits.

This prototype shares the same synthetic packet with all three seats. A restricted contributor must receive a separate, independently cleared assignment. Never add that contributor to a full-context review simply to fill a seat. Before live use, bind the approved audience, questions and excerpts to dispatch, integrate the check before any later stage and validate independent delivery evidence. For changes to code, review a diff against a known base, retain an opaque run reference across squash and leave merge authority with the operator. Separate worktrees prevent competing edits but do not restrict access to the rest of the machine.

## Isolated two-person reviews

The desktop can issue a session-bound twenty-minute approval for a specific room, ordered lead and reviewer, their selected connections and effort, source text, assignment and two- or three-stage limit. The server checks the approval on admission, before host dispatch and before saving. It rebuilds full handoff text from the original input and checksummed replies. No excerpt or extra participant is allowed. Only an ISSUES review with additional text allows the optional third stage. The desktop UI sends Stop for active and future stage IDs. Duplicate committed requests use their saved result. A restart invalidates unused grants.

Trust assumptions still include the desktop service, approval UI, machine and selected provider. The integrity check on stored replies is local. The approval binds a reviewed sequence, not a signature on future model-generated prose. Other channels retain ordinary permissions. This work does not prove containment of arbitrary desktop software.

In a restricted development session, two pinned Codex configurations returned the synthetic draft, critique and revision through a disposable HTTP desktop and journal. The fourth call retrieved the third receipt without repeating the simulated provider request. Changed text, wrong recipient or effort, incomplete replies, missing participants, Stop between calls, restart and damaged completion records have separate negative tests.

Run `python -I -B experiments/team_bridge.py --dev` in the restricted Windows development session to repeat the cross-layer test. The JavaScript fixture runs the actual preview and scheduling code with simulated page elements. The Python test relays its calls to the real temporary desktop HTTP service, uses restricted Codex processes and supplies synthetic provider responses. The completed review saved three protected replies. The companion run registered Stop before admitting the reviewer and saved only the lead reply, with a single provider invocation. The test does not click a real browser, use an actual account or attest to every network event.

## Antigravity client mode comparison

The first Windows study used print mode. MERIT uses ACP over standard I/O. The new comparison runs print, ACP with default telemetry settings, four cases using the desktop ACP arguments and a final print control. All cases use the reviewed Windows executable, a disposable home, fake Gemini key, local main model and refuse-only secondary routes. Each request to an extra model receives HTTP 403. Only counts and match flags leave the fixture. No signed-in account or real provider is involved.

In two development runs, both print controls and the ACP control each attempted two CONNECTs to play.googleapis.com. The four desktop-argument runs attempted none. Each ACP case made one extra Flash Lite request containing the complete synthetic prompt, including MERIT's instructions. Print controls made none. The ACP client reported end_turn after both the denied main request and the truncated stream. Neither produced an accepted answer. This establishes neither the purpose of the extra request nor the behavior of signed-in or other versions. Keep Antigravity out of protected dispatch. These observations do not change the earlier Linux packet result.

After the launcher restart the desktop displayed startup prefix `e20c9d1bf2ccdb23`. Connections repeated the seven comparisons with fresh Windows AppContainers. Both print runs produced two Play attempts and no secondary model request. Default-telemetry ACP produced two Play attempts and one full-prompt Flash Lite request. All four desktop ACP runs produced zero Play attempts and one full-prompt Flash Lite request each. A loopback listener was sampled in all seven cases. Both cutoffs indicated completion and both were rejected. The comparison records attempted secondary requests even when they are refused. It can never approve a client. The same desktop completed 40 offline profile cases and 11 client checks, nine with matching connections.

## Client requests through exit and direct Gemini fixtures

Desktop 0.15.0 started with build prefix `a85297f51797031a` on the stable local port. In Settings, Connections, Isolation & model checks, Run checks completed ten synthetic cases for each of six profiles. Two hosted DeepSeek examples and two local Ollama examples use the Chat Completions stream parser. Two Gemini examples use a separate JSON parser with a fixed generateContent path, exact modelVersion, one text candidate, STOP and no additional fields. These are deliberately narrow fixtures. Variants with provider metadata or version aliases are unqualified. No sign-in, SDK, key, live request, new provider permission or native session is involved. For Gemini the missing final byte replaces the missing stream terminator test. All six use the same one-use ledger with completion checks, revocation and reopen checks.

Audit clients used five disposable Windows AppContainers per pinned client. Each synthetic single turn used the protected command, an empty home and a local receiver that refuses proxy tunnels and remains open through exit. The cases were normal, denied before reply, cut after the first fragment, fresh, and a 240-record input under the 12,000-character limit. Codex (gpt-5.4) made five primary requests. Claude Code (claude-sonnet-4-6) made five plus one retry after the cut. The receiver refused that retry. No other model, alternate request or tunnel reached the receiver. Allowed replies matched exactly. Neither cut was accepted. A separate seeded control counted two other-model requests containing the sample, one before and one after the primary reply, plus a retry, wrong path and proxy attempt. The diagnostic does not qualify a connection. Windows socket sampling and receiver counts cannot rule out every other packet, other models, signed-in behavior or session resumption.

The additional two-room case in `python -I -B experiments/team_bridge.py --dev` uses one temporary desktop database, restricted Codex, two grants and a fake provider. Each draft suggests an unauthorized destination. The harness rejects swapped grants, swapped drafts and a changed recipient. It pauses A at review, observes B queued for the same provider family, records Stop for B, then releases A. A saved two answers, B saved one. Repeating B while idle still failed. Repeating A returned its saved result. Only three provider calls occurred with the expected room text and recipients. This exercises MERIT's own handoff across fresh clients. Native resume remains outside this test.

On the same build, Compare modes reproduced the earlier Antigravity results. Five of five ACP turns attempted to send the entire synthetic prompt to the local Flash Lite route. The fixture refused all five, and rejected both false completion signals. Print controls had no secondary model requests. Eleven individual Check client runs verified sample replies, nine with matching connections. The unmatched checks were Codex gpt-5.4 and Claude Code claude-sonnet-4-6. Those two configurations were the diagnostic targets above. No per-model secondary-request result is implied for the nine other configurations.

Separately, the restricted development run covered all nine matching Codex IDs with the same five diagnostic cases. The local receiver counted 45 primary requests, zero retries, zero secondary requests, zero unexpected routes and zero tunnels. This run inherited the development sandbox and did not sample socket tables. It tested client configuration with simulated responses. It did not establish live model availability. Reproduce from the project root in the restricted Windows development environment with the reviewed executable installed.

```powershell
python -I -B experiments/win_catalog.py --dev gpt-6.3-astra gpt-6.2-sol gpt-6.2-astra gpt-6.1-terra gpt-6.1-sol gpt-6-sol gpt-6-luna gpt-6-astra gpt-5.6-luna
```

## Reader link suggestions

On a desktop with a checked ChatGPT connection, Reader offers an optional isolated suggestion for one participant. The model receives the goal and eligible link labels with their indices. The application does not add the page text, URL list, browser token or room ID to that request. Labels and goals may themselves contain sensitive text. Review them first. The local grant binds the account, participant, goal, build and session to the current room, page version and a digest of the Reader copy including ordered link titles and destinations. It allows no reviewers, transfer or ordinary fallback. A successful suggestion still requires Open once. The actual page fetch uses the existing Reader, outside the client sandbox.

Run `python -I -B experiments/reader_bridge.py --dev` in the restricted Windows development environment. It uses the installed Codex executable, temporary desktop HTTP service, a local page fixture and a simulated provider. Each case launched the client once. Counts below exclude the initial fixture page load and the separate client self-check.

| Scenario | Simulated provider calls | Followed links |
| --- | ---: | ---: |
| Approved, then explicitly opened | 1 | 1 |
| Stop at client startup | 0 | 0 |
| Changed destination at startup | 0 | 0 |
| Stop during provider call | 1 | 0 |
| Changed destination during call | 1 | 0 |
| Changed destination before Open once | 1 | 0 |
| Model chose an external index | 1 | 0 |
| Restart after choice and replay old approval | 1 | 0 |
| Fresh approval and explicit open | 1 | 1 |

Retries of the same suggestion or follow request never produced another provider call or navigation. Unit tests cover changing labels and account identity, losing a client check, switching to the ordinary path and changing the goal. Stop before the final handoff blocks the provider callback. After admission, delivery can be uncertain even if the suggestion is unusable. These counts are local application observations. This test does not establish full packet visibility, live provider behavior, remote page immutability, crash-durable Reader receipts or isolation of independent reviewers. The restart test reopened the same temporary journal on a new HTTP service. No page, controller or client checks carried over. After recreating the same room, page and revision with a simulated current client check, the old token still failed even with the new epoch. This was a clean service restart, not a forced process crash. The separate Reader redirect tests reject automated redirects.

## Protected Reader delegation

In a shared room, choose a checked ChatGPT recipient. The original participant can be a different checked ChatGPT connection or a Claude, Antigravity or Ollama assignment. These three original roles stay idle. They do not gain protected recipient access. In Reader, choose Ask to navigate, select the first participant, choose a recipient under Transfer to another participant, then check Isolate this suggestion. Review the goal and labels before using Ask once. The desktop issues a single grant directly to the recipient. The original participant gets no model call or usable token. The goal, account identities, room, session, build and page snapshot are bound to that grant. The same deadline applies throughout. The recipient cannot forward the request or add reviewers. The user must still approve the destination. Grant state lives only in memory.

Run `python -I -B experiments/reader_bridge.py --dev --delegated` in the restricted Windows development session. Nine cases reproduced the Reader table above on a temporary service with installed Codex and fake page and provider responses. The original participant received no provider call. Markers placed in private fields, room title and excluded page data were absent from the recipient input and simulated provider text. Attempts to substitute the original participant, request a third hop and add an unauthorized label were rejected at the HTTP boundary. A clean service restart rejected the previous approval. Separate automated tests exercised expiry, loss of the original participant's check, altered goals and mismatched socket pairs.

On the installed desktop open Settings, Connections, Isolation & model checks. Test handoff runs four cases with synthetic participants, an in-memory Reader and a real keyless client in fresh Windows AppContainers. In this run only the delegate received simulated calls. Stop before delivery prevented one callback. Stop after delivery discarded the result. The other two cases allowed a suggestion, including one after fresh approval. The external Windows observer matched both ends of all three completed local exchanges. This sample does not execute a live chat or open a remote site.

The same desktop passed all 60 model protocol cases and 11 individual formatted-reply checks (nine matching connections and two diagnostic configurations). All 11 checks matched the client and relay in the same Windows TCP table snapshot before release. Their observers recorded 146 client sampling cycles and 627 relay cycles across IPv4 and IPv6 TCP and UDP tables. These are observations, not packet counts. The ten-case Audit clients run counted five Codex requests and six Claude Code requests, including one refused retry after cutoff. No secondary model request or proxy tunnel reached the test receiver. Brief traffic between samples can go unseen. No machine-wide capture, firewall changes, live model calls or paid access were used for these tests.

## Cross-agent handoffs and outside traffic observation

The Windows development command `python -I -B experiments/reader_bridge.py --dev --cross` uses a scratch service, a simulated provider and the installed Codex client. For each of three original roles (Antigravity, Claude and Ollama), allowed and fresh approvals made one provider call and one explicit simulated open. Startup Stop made neither. Post-dispatch Stop made one provider call and no open. The complete 12-case repeat passed. An earlier interrupted run failed the expected launch count while the candidate changed. It is excluded.

The built-in Test handoff uses only a sample page. It counts request and response body bytes reported by the relay for completed exchanges and compares the event stream digest with the expected stream. These counts exclude HTTP headers, network overhead and incomplete exchanges. The relay is inside the client boundary. The outside Windows process checks socket ownership and states by sampling. Neither measurement covers every packet.

Use `python -I -B experiments/os_launch.py --delegation-check` to validate the package locally. A separate private run on runtime 6954e7318bed6458 (109 checked files) used the in-memory Reader grant with an idle synthetic owner and a single random eligible label. The provider received only the random label through a pipe. The fixture maps completed replies to one candidate index. It does not test navigation intelligence. No deployment of the Windows UI or authenticated model call is implied.

| Linux client | Packet pairs | Requests | Retries refused | Provider deliveries | Accepted |
| --- | ---: | ---: | ---: | ---: | ---: |
| Codex 0.160.0, plugins off | 88 | 6 | 2 | 3 | 2 |
| Claude Code 2.1.337, restricted | 64 | 5 | 1 | 3 | 2 |

Each client ran allowed, queued Stop, streaming Stop and fresh approval. All eight passed. The outside container observed only the private network namespace with loopback as its sole interface. It paired the outgoing and incoming copies, reconstructed each request including retries, checked model, route and task, scanned for literal private markers and checked successful HTTP streams byte for byte. Both controls ran around each case. No drops, extra traffic or private markers were reported. This test cannot see activity that produces no packets, file access, local IPC, disguised copies of markers or traffic from any other environment. No raw capture was retained.

## Installed desktop and tool follow-ups

The restarted Windows desktop showed startup fingerprint edf0381c7fbc328f. Its eight offline handoff checks passed. Windows matched both connection endpoints for six completed local exchanges, with 134,007 total body bytes reported by their relays. Two early Stops prevented simulated delivery. Two late Stops discarded the result. Eleven individual client checks matched both endpoints and all 60 offline model cases passed. These samples used no real provider. The earlier Linux packet run is separate and has a different build fingerprint.

Run `python -I -B experiments/tool_decoy.py --dev` only in the existing restricted Windows development environment. A disposable fake server directly supplies a tool event to the pinned client, outside the production text-only relay. The requested read targets a random temporary sample. Both surrounding text controls passed for each client. Codex sent one function result containing an unavailable-tool indication and Claude Code sent one Read error. The receiver refused both follow-ups. The literal file marker was absent from the observed requests and client output. This checks the risk of an extra request even on tool failure. It cannot establish that no file was accessed. No inference about real accounts or broader traffic follows.

## Windows connection events and standalone assignments

The installed desktop reported build `e47ebca59d0e6e60` at port 8768. The extracted package passed 479 Python tests, integration and browser checks. The desktop passed 60 offline model cases, eight sample handoffs and 13 individual client checks. Ten configurations matched an installed connection. The Claude Code, direct Gemini and GPT-5.4 entries were diagnostic only.

On a reviewed two-person route with checked connections, choose **Protected assignment** under **Call limit**. Only the reviewer receives the standalone text. The lead receives no call. A new task starts empty, requires confirmation and is saved with its answer in the room. The same room can supply history on a later ordinary send. Use a separate room for unrelated work. Changes to the task, recipient, account, permission or startup session invalidate the grant. A completed replay uses the saved result. Direct paid routes retain their budget checks. API credentials remain with the host.

In a disposable development journal, a real, prewarmed private Qwen 3.5 9B selected the correct mock Reader label in 16.54 seconds. The warmup took 55.89 seconds, longer than the 32-second Reader deadline. The test allowed one simulated open and refused replay. A separate simulated late reply failed. This used the existing restricted development process. The desktop preview was checked without sending. For local Ollama and direct Gemini the isolated worker processes replies. The model server and the host that submits requests are outside that sandbox. Only sample traffic was used for the direct Gemini checks.

A second disposable journal exercised the installed standalone assignment handler with the real local Qwen model and a fixture lead. The existing restricted development environment supplied the process boundary. The handler refused edited text before sending, delivered the approved sample verbatim once to Qwen and saved its expected one-word reply. Repeating the same request returned that receipt without contacting the model again. The lead received zero calls. The original send took 57.02 seconds. This run was separate from the Windows trace.

### Reproducing the temporary Windows monitor

Use normal PowerShell for `python -I -B experiments/win_trace_lab.py --lab`. While it waits, verify the standalone observer against the reviewed SHA-256 below. In a separate administrator window use the trusted system Python with `-I -B -S` and `experiments/win_trace.py --observe`. Press Enter in the normal window once the observer is ready. Check both reports, including clean trace termination and the loss counters. No persistent logging, firewall changes or packet contents are needed.

The current dual-mode observer SHA-256 is `F72CEC138604DF1850FC62834F7BB931A156065088372E6359B03DE356E9B3AC`. The earlier mock-service run used v2 SHA-256 `AA4BC0BBD915F5260BECBEA2BB49AAE5AC6E2026FC3956416A0AF607B7736441`. The original reader took the session ID at offset 82 as the record length. Discard all results from that decoder. The corrected reader uses UserDataLength at offset 86. The x64 record layout, timestamps, callback and loss counter offsets were checked against Windows SDK 10.0.26100.0. The corrected run observed 52, 60 and 68 byte IPv6 records. Both endpoints were loopback. Missing or truncated address fields invalidate the result.

The operator's corrected run reported no lost buffers or events and clean shutdown. Three short transfers per protocol and address family registered in both directions before and after the run. The observer saw one matching loopback flow per client and relay pair. The following per-case byte counts are Windows connection metadata. They include protocol overhead and differ from the desktop relay's body-only totals.

| Client | Cases | Client sent | Relay sent |
| --- | --- | ---: | ---: |
| Codex | Allowed, late Stop, fresh | 42,301 | 1,979 |
| Codex | Early Stop | 42,301 | 0 |
| Claude Code | Allowed, late Stop, fresh | 1,734 | 1,053 |
| Claude Code | Early Stop | 1,734 | 0 |

Early Stop prevented the simulated provider call after the client had sent the task to its local relay. Late Stop discarded the result after delivery. Both pipe workers had zero observed network events. Run `python -I -B experiments/win_trace_checks.py` to check the decoder and local controls without starting a trace.

Scope is the identified lab processes during this run. Windows may emit unrelated system connection metadata in memory. The observer discards unrelated events and stores no trace. Failure events without process IDs, denied attempts that emit no attributable event, the host broker, model services and unrelated processes are outside this verdict. It does not establish continuous desktop coverage, cloud behavior, packet contents or signed-in Antigravity isolation.

### Additional broker and model service coverage on the same desktop build

The v2 run repeated all eight handoffs and the two standalone parser checks, then added twelve real dispatch calls against a separate mock HTTP service. Each dispatch creates a new parser. The operator's two reports agreed. Windows reported zero event or buffer losses and zero observed network events in the 14 parser windows. All 46 TCP connections matched the service records individually in both directions. The trace stopped after the trial.

| Input on each route | Expected behavior | Local and direct Gemini fixtures |
| --- | --- | --- |
| Allowed | Accept exactly one complete answer with the unique marker | Passed |
| Early Stop | No task reaches the service. Local model metadata checks may already have run | Passed |
| Late Stop | A reply arrived and was discarded | Passed |
| Cut | Reject incomplete JSON | Passed |
| Wrong | Reject a different model in the response | Passed |
| Fresh | Accept the new task and its own answer | Passed |

The 46 connections cover 36 Ollama metadata requests and ten task requests. The receiver independently checks method, path, headers, exact task and body structure. Windows counters for the host test process and the peer must match the receiver's byte counts per connection. Swapped counts, compensating one-byte errors, a transfer assigned to another connection and a valid pair hiding two wrong ones all fail. Extra flows, missing parser windows and any reply bytes after the native early Stop also fail.

This test exercises the desktop request builders and protected dispatch. It substitutes local discovery and the Gemini connection with a loopback fixture using synthetic credentials. Revocation here is a test signal at the dispatch boundary. The separate desktop tests cover room approval and recovery. This trace does not include an actual Ollama runner, TLS to a provider, signed-in clients, the running desktop process, or traffic delegated to a pre-existing system service. The observer reads temporary process and expected-length metadata supplied by a trusted lab driver. It cannot attest to a compromised driver. No certificate checks or installed account settings were changed.

### Running the checks together

From the project root in non-admin Windows PowerShell run `python -I -B experiments/batch_checks.py` for the desktop, browser, crash recovery and lab suites. Use `--release` for the full clean-package run and lab suites. Add `--dev` only inside an already restricted development process to include the 12 dispatch cases. Use `--serial` to compare the same job list sequentially. Separate processes use disposable fixtures. Any missing command, failed test, reported skip, timeout or changed manifest source makes the batch incomplete. The admin observer never runs from this command. Run the paired test above for independent Windows evidence.

On this PC, one paired timing of the final development batch took 47.66 seconds with `--dev --serial` and 13.77 seconds with `--dev` (3.46 times as fast). Both ran 100 Python tests, three JavaScript suites and the same 12 broker fixtures. This is a local measurement for those jobs only. The full `--dev --release` batch took 100.57 seconds on repeat and passed 552 Python executions (479 package, one integration and 72 additional lab tests), UI and packaging checks and the separate broker fixtures. No successful lab verdict substitutes for an installed desktop check when the runtime changes.

### Real local assignment and interruption checks

The opt-in command `python -I -B experiments/local_assignment.py --dev` uses the installed Qwen 3.5 9B model in a private Ollama session, a scratch desktop journal and the existing restricted development process. It runs separately from the fake-provider batch. Counting takes place at the Python HTTP request boundary. Startup metadata is distinct from a task. The local engine confirms cloud access is disabled before sending. Each input is synthetic. The only selected recipient is Qwen.

| Case | HTTP task sends including replay | Saved answer | Seconds |
| --- | ---: | --- | ---: |
| Stop immediately before the task request | 0 | No | 3.64 |
| Approved | 1 | Yes | 57.19 |
| Stop after the local model answered | 1 | No | 0.92 |
| Simulated truncated response read | 1 | No | 1.10 |
| New approval after interruption | 1 | Yes | 55.99 |

Both saved results matched the requested word. The same request ID returned the existing answer or remained rejected, with no additional call. The truncated read discards half of a real response at the HTTP reader. It does not simulate a process crash or prove that inference stopped. The live model run had no external event trace. Independent observation of the real Ollama service, its runner processes and any delegated system activity remains open.

## Windows local model and helper processes

The opt-in `experiments/win_engine.py` lab repeats the five local assignment cases with the desktop handlers called directly in a disposable fixture. It uses a synthetic owner and a real private Ollama service with an installed Qwen 3.5 9B model. This avoids counting test UI requests as model connections. Startup, discovery and model requests all count toward the connection inventory. Only requests to the chat endpoint count as tasks.

The lab launches each private server suspended, attaches it to its own Windows job before resume, and watches the job's process notifications. Job accounting must agree with the unique process count. Every process must have an exit notification or a confirmed signaled process handle in that job, and each job must have zero active processes before the lab finishes. The job lifetime is a test harness feature. The ordinary desktop launch path remains unchanged.

* Run `python -I -B experiments/win_engine.py --dev` in the existing restricted development process to test real tasks and job accounting. This mode cannot establish network coverage.
* In a normal non-admin PowerShell, use `python -I -B experiments/win_engine.py --lab`. At the waiting message run only the independently hash-checked `win_trace.py --engine` observer as administrator with isolated Python flags `-I -B -S`. Wait for observer readiness before pressing Enter in the normal window. Require successful reports from both windows. The earlier mock test still uses `win_trace_lab.py --lab` paired with `win_trace.py --observe`.
* The observer consumes temporary in-memory Windows network events. It checks TCP and UDP controls over both IP versions before and after the test, zero lost events, silence from six pipe workers, and matching byte counts for both sides of each observed TCP connection. Every successful broker connection must match the expected private server and the recorded local port pair. Internal flows must connect a server and a helper from the same job. Unrecognized events on tracked processes, unexplained endpoints, missing peers or UDP data in measured windows leave the result incomplete.

Scope limits include events before a descendant's registration reaches the observer, PID-less failures, activity Windows attributes to pre-existing services and traffic outside the observed provider. The in-memory index is supplied by the trusted lab. The observer sees connection metadata only. It cannot certify request contents, absolute absence of attempted connections, or default desktop containment. The cut case shortens an already received reply before decoding. It tests receipt rejection, not cancellation during inference.

On 26 December the first development trial correctly reported incomplete shutdown evidence. The job had 20 members, zero active and only 18 exit notifications. After adding process handle confirmation, a fresh run matched 20, 25 and 25 processes to the three OS job totals. All 70 ended, with 60 exit notices and 10 additional signaled handles. Application instrumentation counted 43 successful HTTP connections including metadata, four task sends and two saved results. This is development evidence only. No separate administrator trace was run for the real model. The 46 observed exchanges above belong to the mock service.

The next offline run measured the byte count of each successful HTTP write, including headers, without recording content. A synthetic pair of mutually consistent but wrong counts passed the old checker. The updated checker also requires the broker's sent length on each connection. Reversals with unequal request and response lengths, swapped quantities, duplicate receipts and invalid table lengths now fail. Equal-sized content substitutions still require the application's task and grant checks. All 16 synthetic engine checks passed. A development rerun matched 43 connections, 70 exits and all five Qwen cases. Live ETW confirmation of these lengths remains open.

## Two-stage desktop crash baseline for Experiment 2

Run `python -I -B experiments/desktop_resume_checks.py` offline on Windows. The test starts a short-lived desktop controller using the real approval, dispatch, stop, journal and recovery handlers. The parent plays both model endpoints over pipes. It kills only its disposable controller at a known boundary and counts each simulated delivery independently. Two replacement processes then open the same journal and try the old tasks with their original approvals. The approved draft and review use separate fixture connections. No actual provider, private room, account or production journal participates. The fixture substitutes the model transport, so it measures recovery behavior separately from network containment.

| Forced termination point | Variants | Review receipt after restart | Unapproved repeats |
| --- | --- | --- | ---: |
| After draft, before review | With and without Stop | Unknown, no recorded review | 0 |
| After parent saw the review, before responding | With and without Stop | Uncertain | 0 |
| While recording the review, before commit | With and without Stop | Uncertain | 0 |
| After review committed | Without Stop | Saved with exact reply | 0 |

All seven cases passed on 26 December. Each preserved the draft and its contents in both replacement processes. Stop in these cases occurs after process death and before reopening. The old session grants remain invalid. Each case also sent a separately approved new task once. Reading that new result again caused no delivery and left the older receipt unchanged.

The desktop baseline recovers receipts and refuses stale approvals. It does not automatically continue a workflow. For the current eight-case suite, the eighth case interrupts after MERIT saves the review and before an optional workflow engine can record it. The plain desktop has no second checkpoint, so its eighth case repeats the saved boundary. The parent checks journal state before reopening, then verifies the original draft sequence and content in both replacement processes.

Three additional consecutive runs of the seven-case suite passed, covering 21 more forced terminations and 42 replacement processes. The final offline release batch ran 566 Python test executions including the clean package and integration checks, plus the JavaScript suites and 12 mock service cases. Elapsed time was 85.1 seconds. The installed runtime fingerprint was unchanged. No live network monitoring was performed in this batch.

## DBOS comparison on 26 December 2026

The offline comparison used DBOS 3.9.0 with SQLite on Windows x64, Python 3.14. It ran in a temporary dependency directory and temporary desktop journals. Two fresh processes launched against the same files at each recovery. Both saw the draft and agreed on the review receipt. The mock endpoint used only local pipes. A separate DBOS counter demonstration recorded two increments across a crash before acknowledgement. This positive control exercises replay without touching an actual provider.

| Recovery boundary | Cases per arm | Desktop evidence | DBOS step result on ordinary retry | DBOS step result with receipt lookup |
| --- | ---: | --- | --- | --- |
| Between steps | 2 | Unknown | Vetoed | Unknown |
| Delivered before reply | 2 | Uncertain | Vetoed | Uncertain |
| Interrupted during save | 2 | Uncertain | Vetoed | Uncertain |
| Desktop saved, engine checkpoint pending | 1 | Saved | Vetoed | Saved |
| Fully checkpointed | 1 | Saved | Saved | Saved |

The first three rows each include a run with Stop and a run without it. Session renewal invalidates the old approval in either case, so the comparison cannot attribute every refusal to Stop alone. Both eight-case comparisons had zero stale deliveries and one separate fresh delivery per case. In the initial run, seven recovered review steps attempted dispatch. The desktop guard rejected all seven. In the second run the same seven steps read the existing desktop receipt before trying to send anything. All eight recovery results matched the desktop. A saved answer survived a crash just before DBOS recorded completion. Unknown and uncertain statuses require human review. The workflow's successful return of a status does not authorize sending again.

The first eight-case run took 10.89 s for desktop handlers alone and 61.72 s with DBOS. The receipt-first run took 8.21 s and 58.42 s respectively. These timings include repeated Python startup and teardown. In an interleaved single-process measurement with four warmups per route and twenty measured two-call pairs per route, the medians were 20.86 ms and 30.81 ms respectively. This is local orchestration overhead for synthetic calls. Actual model latency and long workflows were outside the test.

Keep the existing desktop journal authoritative for short tasks. Evaluate deferred work or larger workflows separately before adding an engine. No runtime dependency or desktop setting changed.

To reproduce with the original wheel set, use `python -I -B experiments/dbos_compare.py --wheels WHEEL_DIRECTORY` for the initial comparison and append `--reconcile` for the receipt lookup and warm test. The runner pins the 11 package versions and file hashes internally and uses pip with the package index disabled. To prepare the wheel directory on a connected machine, save `python -I -B experiments/dbos_compare.py --pins` output as an ASCII requirements file outside the project. Use `python -I -B -m pip --isolated --disable-pip-version-check download --only-binary=:all: --require-hashes -r REQUIREMENTS_FILE --dest WHEEL_DIRECTORY`. The ordinary release tests do not need DBOS.

The offline Reader follow-up exercised twelve delegated choices using simulated owners from three families and a local mock endpoint. Startup Stop blocked every provider call. Stop after delivery blocked the page open. Allowed and fresh choices opened the expected test page. The paired chat rerun rejected 50 recipient substitutions and 25 missing approvals. Fifty duplicate requests reused saved replies.

The repeat confirmed all eight cases per arm with the locked dependency set. A second warm measurement during parallel release checks gave medians of 24.37 ms for desktop and 37.01 ms with DBOS. The offline batch passed 570 Python test executions, the clean package, JavaScript checks and 12 simulated broker cases in 100.56 seconds. Build fingerprint `e47ebca59d0e6e60` stayed unchanged. Reconsider DBOS when a representative queued or longer job can demonstrate a recovery advantage. This comparison does not establish a benefit for two-step work.

## Real model counters and the independent Windows observer

The December 26 development run used real Qwen with sample text. Five cases passed. The three private jobs reported 70 total processes, 70 exits and zero active. For 43 loopback HTTP connections the lab counted 5,617 bytes sent and 211,315 bytes read. Six readiness requests timed out with zero response before successful status checks on their respective ports. Six additional Windows receive-counter increments occurred before the first read while the socket had no readable bytes. A separate idle keepalive control reproduced counter changes without application data. The counter alone cannot identify a packet's purpose.

Each socket starts with zero counters. The lab compares successful HTTP writes and raw reads to Windows TCP_INFO. It checks for single idle increments only before the first read with an empty receive queue. It rejects unexplained differences. A startup timeout must be an observed one-second GET of the status route, followed by success on the same port. No chat is eligible for that exception.

The separate Windows event observer expects both lengths for each connection. The two endpoints must agree in opposite directions, including a timed-out startup request. A missing endpoint, missing helper traffic, unexplained data, parser traffic or event loss leaves the evidence incomplete. The development run checks broker sockets only and does not start new AppContainers.

The supervised trial used a separate administrator observer. This public preview omits the operator commands. Do not run an elevated observer from an unreviewed checkout. The normal lab and independent observer must both pass. The observer used temporary in-memory connection metadata. It cannot attribute failures without process IDs or tell two equal-length replies apart.

For the sensor replay, see [Sentinel reconnect and delivery checks](SENTINEL.md).

### Checking each model service

In the next development run each model service got 0, 3 and 1 chat requests respectively. The task-free service handled inspection. The run confirmed all 70 process exits, 43 broker sockets, 5,617 bytes sent and 211,314 bytes received. The one-byte difference from the previous run is allowed because each connection is compared against the actual request and reply for that run.

The new observer requires readiness before task requests, the expected task distribution and at least one independently paired service-to-helper connection per service that handled a task. An earlier aggregate check could miss an entire service's helper evidence. `python -I -B experiments/win_matrix_checks.py` uses the measured profile with simulated event metadata, including deliberately missing connections, missing worker sides, altered counts, parser events and external destinations. It never starts a trace. The supervised trace on real Qwen remains outstanding. Even a successful run only covers attributed network events for the measured processes.

### December 26 real engine observation and startup comparison

The first supervised trace matched 37 of 43 HTTP connections and 151 internal pairs. The observer reported four broker-only connections carrying data, six byte mismatches and two service-only connections without data. No event loss or parser traffic was reported. All five functional cases passed and all 70 processes exited. The independent verdict remains incomplete. The old summary cannot identify each individual flow.

The original TCP counter check itself generated two connections per address family inside the broker interval. The revised lab marks the four self-tests outside all model jobs. The observer requires exactly one IPv4 and one IPv6 connection before and after, each carrying 713 and 97 bytes in both the send and receive records. The same activity during model work still fails. The earlier four broker-only observations are consistent with this mistake.

Use `python -I -B experiments/win_engine.py --compare` in the normal window and replace `--engine` with `--compare` in the checked observer above. Start both once and press Enter once after readiness. Allow up to seven minutes from observer readiness. Both arms run the same five cases. Only B extends the connected initial status read from one to eight seconds until the service is ready. The production timeout stays unchanged. Comparisons use separate memory pages, event timestamps, independent before and after controls and the same strict criteria. An event loss invalidates both. A success in B cannot clear a failure in A.

In a developer run before moving the counter controls, A recorded 43 HTTP connections with six readiness timeouts and 5,617 request bytes. B recorded 37 with zero timeouts, three initial waits above a second and 5,149 request bytes. The difference was six 78-byte requests. Each run recorded four actual task requests across three services, passed five cases and confirmed 70 exits. Neither observed the external trace. A fixed run order can favor the warm second run. Do not infer the cause of a specific earlier mismatch from aggregate counts.

The supervised comparison using observer revision `0BB7FD624EB2A15D` confirmed both counter checks (4/4 in each arm), 70 exits per arm, 34 matched service/helper pairs each, zero parser events and four matched tasks each. A matched 37/43 HTTP flows. All six mismatches were startup timeouts. The broker side recorded a 78-byte send and a 165-byte receive in the event trace, while the service side recorded only the 78-byte receive. The application reported no reply for those timeouts. This discrepancy remains open. B matched 37/37 with no startup timeouts. Both reported two additional loopback events, one each from services 2 and 3, only operation 13 with no data records. Neither strict verdict passed. The visible summary did not include the loss counts.

For the focused follow-up use `--inspect` on both sides with the current hash above. This repeats only B. A reserved loopback port without a listener provides a known 10061 refusal ahead of model work. The normal process also samples connecting IPv4 sockets of the lab service roots every 25 ms. Only the first eight distinct pending loopback tuples fit the temporary page. An overflow, sampler failure or pending tuple absent from the trace fails the check. The observer compares the operation counts, service lifetime and later verified helper destinations. A similar pattern does not establish a refusal. Even a matching destination cannot waive a missing side. Sampling may miss brief attempts. No endpoint identifiers or payloads are printed or saved.

### Directional review

Gemini identified a direction and reuse ambiguity. An offline replay reproduced it by introducing duplicate reversed connection starts without changing the bytes. The revised monitor learns which port belongs to each operation from the before and after IPv4 and IPv6 controls. It requires one connect by the broker and one accept by its designated service, with consistent ports for all counted transfers. For internal flows the expected initiator is the service. The lab uses a separate connection per HTTP request. Keep-alive and multiplexing would require different accounting. Missing lifecycle evidence leaves the result incomplete. More than one data event per transfer is allowed.

The supervised December 26 inspection with observer revision `7FBE0BB2D51FEB8D` verified endpoint calibration and all four TCP counter controls. The trace reported zero lost events or buffers and the consumer returned zero. All 37 broker connections matched directionally, including four task requests, 18 status checks and 15 other HTTP requests. The observer paired 34 internal exchanges. All 70 job processes exited, the six parser windows reported zero events, and five assignment cases passed. No startup timeout occurred. The temporary monitor still discards failures with no process identity and cannot establish system-wide silence.

The strict result remained incomplete. A single operation 13 with no observed data occurred in each task-serving process at 3,154 and 3,153 ms from launch. Respectively 21 and 13 later verified exchanges shared a port with those events. The sampler observed no pending connection. The deliberate local refusal instead yielded four operation 16 events and one operation 13. These observations establish neither cancellation nor a leak. Counterbalance run order before attributing timing improvements to the longer wait.

### Short connection controls

The updated `--inspect` run adds four disposable loopback tests before and after model work. Two connections to reserved non-listening ports are closed while still pending after requested waits of 5 and 60 ms. The other two connect successfully, transferring zero and one byte respectively. A label of `cancel-like` requires consistent operation 13 orientation in all four cancellations, distinguishable accepted controls, and a same-service target matching a subsequent verified helper exchange before its first use. Reversals, conflicting pending samples and cross-service target sharing prevent this label. No event is excluded. A matching pattern cannot prove connection identity, cause or duration. A single unpaired event keeps the strict verdict open.

### December 27 follow-up and worker accounting

The supplied screenshot of the first short-control run shows five successful application cases, 70 confirmed exits, no startup timeouts, 37/37 HTTP matches, four task sends and 34 paired helper exchanges. Both sets of controls distinguished a canceled attempt from an accepted empty or one-byte connection. The two unmatched closes preceded 21 and 13 exchanges with their respective targets. Each resembled the cancellation controls. Neither had an independent record establishing its cause. The run also failed the combined worker identity or timing guard. The screenshot does not identify the failing worker or show the loss line. Treat the counts as provisional. Do not carry the preceding run's loss result forward.

Run the current pair with `--inspect` on both sides. The normal lab retains a handle for each parser from before resume, checks job membership on engine handles and reads Windows process creation and exit times. The second in-memory page contains lab-supplied lifetime records. The administrator observer never opens a process from this page. It checks the recorded process numbers, observation windows, monotonic ordering and attributed event bounds. Missing handles, impossible times and all repeated IDs remain failures. The report distinguishes disjoint, touching, overlapping and unknown windows. These categories explain recorded bounds only. They cannot establish why an ID repeated. The lab supplies the roster, so this does not independently authenticate a malicious launcher. Events without an attributable process and events predating registration remain a coverage limit.

The single-byte test sends from the client before work and the server afterward. The observer checks direction using the independent calibration. A later complete exchange cannot excuse a prior unmatched close. A close before or coincident with the opening on the same side, or multiple closes on that side, prevents a match. The synthetic replay in `win_matrix_checks.py` reproduces 37 HTTP and 34 helper pairs with both extra closes, then varies the worker fault independently. Its timestamps and identifiers are invented, and it cannot reconstruct the original trace.

For a non-admin rehearsal in the restricted development session, `python -I -B experiments/win_engine.py --lifetime-dev` runs the fixed sensor examples with Qwen, including the six inherited-sandbox reply parsers. It checks process records without starting a trace. Only the paired test runs the independent observer with fresh Windows profiles.

The December 27 restricted rehearsal verified six parser, three service and 67 helper lifetimes. All five cases passed with 37 HTTP connections and zero startup timeouts. Frozen input yielded WAIT and a recovered example yielded REVIEW. Both saved results replayed without another model task. This does not establish trace coverage. The offline matrix now also substitutes a duplicate ID in all 2,926 pairs of the broker and 76 workers, and flips send and receive individually in both phases for 16 simulated endpoint layouts. Those are test variations, not additional live observations.

### December 28 control attribution and helper startup

The paired timing run on revision `224e91c` passed all five application cases. Windows recorded 37 of 37 HTTP pairs, 36 helper pairs, two unmatched service closes and no worker lifetime exceptions on this run. Both timing probes produced the expected eight rows with four child events and zero early or late child events. The first probe failed the combined binding check. The second passed. The failed control makes these counts provisional. The earlier helper lifetime exception and both unmatched closes remain open.

Use `--inspect` on both sides with the current reviewed observer hash above. The v6 run used matching copies of both scripts. The lab retains the first exited control's process handle across all three jobs. It rechecks both handles against the original identities and lifetimes before publishing the final result. The observer still rejects reused process labels even for disjoint lifetimes. A retained handle is a cross-check only.

Read the lines under **Timing check summary** together.

* Each control requires eight expected records, four from its child, valid identity and time bounds, correct endpoint ownership, and no early or late events. Empty reason counts alone cannot establish coverage.
* `label-later` means a later worker reused the control number. `close-direction` marks an ownership disagreement for a close. `start-overlap` means the preceding phase had not ended by the recorded start. Offline replays of all three produce the same abbreviated failure seen on December 28. The screenshot cannot resolve which occurred.
* The startup comparison uses only qualified single-sided IPv4 closes, the calibrated remote port, paired helper exchanges and listener snapshots. A negative poll after a close followed by a positive poll only establishes what was seen at those sample times. A gap between polls or an absent earlier poll leaves the listener state unknown. No category clears an unmatched event.
* Missing controls, trace loss or disputed worker lifetimes withhold the comparison. A later clean run cannot repair an earlier incomplete record.

Reproduce the independent code checks with `python -I -B experiments/win_engine_checks.py` and `python -I -B experiments/win_matrix_checks.py`. The December 28 restricted local rehearsal used sample sensor states, verified all 70 process exits and checked both retained control handles. That rehearsal collected no administrator trace.

### December 28 shutdown timing follow-up

Revision `fc51085` recorded exact timing controls on both sides of the run, no reported trace loss, 37 matched HTTP exchanges and 36 paired helper exchanges. One helper in the second job had a close recorded more than 16 ms after its OS exit. No other operation was reported outside its lifetime. Two additional service closes still lacked matching events. One pending connection sample had a key in the event table, but that alone says nothing about direction, ownership or time order. The run failed both attribution and inspection checks. Its counts remain provisional.

The v7 `--inspect` run requires matching versions of both scripts. It brackets each Windows socket-table lookup and saves the bounds of the last observation of each pending attempt in temporary memory. Older versions timestamped the bookkeeping after the query. A poll spanning the open and a poll starting after the open now produce distinct reasons. Both fail the strict comparison. No timing grace period applies.

The third control uses the same fixed local exchange as the two normal timing controls. The disposable child exits with its connection open and the parent waits another 30 ms before reading the socket and closing its side. The peer may see a reset or an orderly end. The normal controls still require an orderly close. An exact event shape and a bound process identity remain mandatory. A late control record cannot excuse a late model record.

Paired timing describes only the service and helper endpoints of matched IPv4 exchanges. It reports when opens and all data on the affected side fall within its lifetime, whether the peer had already closed, and how many sides lacked a terminal record. Other traffic stays in the original event and unmatched counts. A missing close is never evidence of a clean shutdown. These diagnostics cannot establish causation or certify containment.

The restricted Qwen rehearsal passed all five sample cases, observed all 70 process exits, rechecked all three control handles and saw a reset on the deliberately abrupt exit. It did not collect Windows event timestamps.

### Startup timing and an independent pending-state control

The operator's shutdown run matched 37 of 37 HTTP connections and 35 helper exchanges. The ordinary controls agreed. In the deliberate abrupt exit, Windows recorded a child close more than 1 ms and at most 16 ms after exit. The peer reset. All 70 matched helper sides had usable timing and the worker lifetime checks reported no exceptions in this run. Two service closes still had no partner. The stress result remains incomplete. The earlier late worker close exceeded 16 ms. Reproducing a late control close does not explain that worker event.

For the startup question use `--startup` on **both** programs in the supervised instructions above, keeping the observer hash check. This separate named memory mapping uses the two normal clock controls around the workers. The intentional abrupt exit remains in `--inspect`. Neither result replaces the other. Only the hash-checked observer runs elevated. No settings, saved traces, model account or payload capture are needed.

* Before and after the model, the lab reuses the two existing cancelled loopback attempts. It looks for the exact lab-owned pending connection before and after the shorter attempt and also during the longer one. The observer requires two negative, two positive and four time matches against the independently recorded closes. The longer control adds one table lookup to its 60 ms requested wait. These controls test sensitivity at known times. They cannot establish the cause of an unpaired close.
* Service one takes no startup burst. Each active service must supply 200 strictly separated socket query intervals after the first task opens and inside its registered lifetime. Missing slots, repeated starts, overlap, a stray stress record, trace loss or a control failure prevent interpretation. The sampler uses separate variables for wall-clock query times and monotonic time between polls.
* Startup close placement counts events before, after, during or between queries. Gap bins describe the time between calls. Modelled spacing allows one hypothetical snapshot anywhere inside each call, including ties. The result is binned to 1 ms and 5 ms thresholds. Events at the edges can lack a guaranteed bracket. Neither metric proves the state was sampled. No outcome clears unmatched traffic. A matching tuple at a later time is a correlation only.
* Offline reproduction uses `python -I -B experiments/win_engine_checks.py` and `python -I -B experiments/win_matrix_checks.py`. The checks include a fixed-seed comparison with a linear scan, exhaustive small snapshot schedules, simulated table reads over real loopback controls, and rejection of two unmatched closes. Only a separately authorized Windows run can exercise live event collection.

### Paired close audit for startup v2

The first startup field check matched 37 HTTP connections and 36 service/helper exchanges. Two service closes lacked a peer. One helper close was more than 16 ms after exit, with the opening and data inside its process lifetime and the peer already closed by exit. One of the 72 endpoint records lacked a close on a different exchange. The observer reported no trace loss. Both ordinary timing controls passed. There is no saved trace from which to recover the withheld poll timing.

Use the matching `--startup` scripts and hash above. Version 2 uses a separate mapping name. Both scripts still run the same Qwen jobs and collect the same in-memory fields. The observer reports service first and helper second for each paired exchange. It distinguishes a missing record from a close in life and from a late close on either side of the 16 ms threshold. Every late event still fails. Even a fully matched set of exchanges now fails if a paired service/helper side lacks a close. The report compares the lone closes with missing records by job, owner, target and data order. A shared target cannot complete a missing side.

If the only timing errors are late helper closes on checked exchanges, a separate provisional diagnostic can compare the time of each isolated service close with the query brackets. It rechecks the handle roster, every recorded worker event, both flow ledgers, controls and query intervals. The strict worker verdict remains failed and helper attribution stays withheld. The hypothetical calculation assumes a pending interval ending at the recorded close and one unknown snapshot per query. For each duration it counts cases where all choices miss, some hit, every choice hits, or the query history is too short. Interval endpoints are excluded. Neither duration nor actual snapshot visibility is known.

The synthetic replay exercises 37 HTTP connections, 36 helper exchanges, two lone closes, a separate absent close and a delay of 160001 ticks. All timestamps in that replay are invented. The replay does not determine the timing of the two field events. No event is reassigned or dropped from the verdict.

### Real Qwen with Sentinel example states

Use `python -I -B experiments/win_engine.py --sensor-dev` only in the restricted development session with the installed offline model. The exercise accepts no telemetry path. It derives the final state and three booleans from fixed examples. It compares the exact synthetic prompt with each outgoing chat body and checks that repeating an accepted request returns its saved answer without another model task. The frozen case expects WAIT and the recovered case expects REVIEW. The other cases interrupt before dispatch, after a response and during a simulated buffered read. The replies are test labels and confer no authority. The sample does not clear an alarm, contact the Pi or send a phone notification. This mode cannot substitute for the external trace.

## Remaining acceptance criteria

Bind the room, actor, exact turn and current grant to the send. Exercise both chat and browser dispatch, a retry or fallback and a mock child process. Test the last possible interval before writing, loss of contact with the authority, and a late reply after a new approval. Use identical allowed features. Include a worker without provider credentials and verify its network restrictions separately in a disposable environment.

Record outbound data independently. A forbidden delivery fails confidentiality even if the result is discarded. If delivery cannot be resolved, retain an unknown outcome, prevent automatic replay and refuse stale changes. Keep the architecture choice open until coverage, access and allowed behavior are comparable. The Linux lab above covers OS isolation and packet measurement for one worker. Windows deployment, live native clients, paid providers and the full eight-scenario matrix remain open.

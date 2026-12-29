# Sentinel 01 reconnect and delivery checks

## Does the timestamp advance while USB stays connected?

Keep USB plugged in. Use a workstation that already knows the Pi's SSH host key. From the unpacked kit directory, replace the example LAN address with the Pi's private IPv4 address and supply the Pi account name. Use a new output directory for each run.

```powershell
python -I -B -S sentinel.pyz --lan operator@192.168.10.30 --baseline --prompt --out baseline-01
```

This mode makes one local SSH connection. SSH checks its existing host key and reads the small collector program through standard input. The collector polls only the Pi's local exporter. It does not install anything, open the serial port, modify services or send alerts. The workstation stores validated rows, a JSON report and an HTML report. Normal SSH session logs on the Pi may still record a connection.

The default is key-based sign-in. With `--prompt`, OpenSSH may ask for a password in the terminal. Do not enter credentials anywhere else. Stop if host verification fails. Use a normal non-administrator account. This mode bypasses SSH aliases and user configuration, disables forwarding and accepts only private IPv4 targets. A clock discrepancy over five seconds or an incomplete connection stops the transfer. Complete earlier polls stay in the new folder.

Open `baseline-01/index.html`. Look at the age of the reading, then check the timestamps. Five successful polls could still be five copies of the same sample.

A baseline needs at least five healthy polls roughly 30 seconds apart. The collector and USB link must stay connected. Every poll needs both temperature and humidity, and the run must contain at least two distinct source timestamps.

That tells you what the exporter reported during the run. The reading may already be stale by the time you open the report. The baseline leaves two questions open. Did the sensor physically take a new sample, and does the system recover after a disconnect?

To repeat the analysis without a network connection, use `python -I -B -S sentinel.pyz --review baseline-01/readings.jsonl --baseline --out baseline-review`. With `--baseline` the exit status is 0 for a qualifying recording, 1 for incomplete evidence or 2 for invalid input or transport failure. With `--lan` and no baseline flag the tool records an extended exercise. Leave hardware connected during a baseline.

## Portable field kit

After a cached reconnect the alert preview waits for two distinct, complete healthy readings with reported times strictly later than the first cached poll. A duplicate cannot advance the count or move that cutoff. Another disconnect starts the count again. The raw state may already appear healthy while the alert remains open. This conservative check assumes comparable clocks and can delay recovery when the source clock lags. A sequence number from the hardware would provide stronger evidence. No phone delivery occurs in these exercises.

Open `Sentinel.html` in a current desktop browser. The six examples run entirely from that file. Switch between Full recovery, Frozen sensor, Collector down, Unstable USB, Fast reconnect and Baseline only. Expand the poll table to compare source age with elapsed time. All six contain invented measurements.

The portable tool requires Python 3.10 or later with SQLite. No pip packages, installer, cloud account or permanent service are needed. For an offline example from the kit directory run the following in a terminal.

```sh
python3 -I -B -S sentinel.pyz --demo recovery --out rehearsal
python3 -I -B -S sentinel.pyz --review rehearsal/readings.jsonl --out review
```

Use `python` on Windows. Each command needs a new directory name. Open the resulting `index.html` locally. The JSON report includes every input measurement and proposed phone event. Store results privately. The report separates the historical outcome from age at review time. Reimporting an old healthy capture should show stale data at review.

For a supervised recording copy only `sentinel.pyz` and `SHA256.txt` to a private directory on the Pi. From that directory the following command checks the copy and records 16 polls over about 7½ minutes. The checksum detects transfer errors. Compare it against the original kit's checksum to verify the intended version.

```sh
sha256sum -c SHA256.txt && python3 -I -B -S sentinel.pyz --pi-local --count 16 --out field-01
```

Observe two complete readings with increasing source times. For a supervised test on a spare rig, disconnect only the sensor USB after the baseline. Keep the Pi running. Wait until the source age passes 120 seconds while USB shows down. Reconnect, then watch for an old reading followed by two new readings. A cached reading may never appear. In that case the report leaves that check open. If interrupted, the completed polls remain available in `field-01/readings.jsonl` for a separate review.

The replay requires one uninterrupted recording with no polling gap over 60 seconds, at least two USB-down observations spanning at least 30 seconds, an observed source age over 120 seconds during loss, the last baseline sample held on reconnect and two newer healthy readings. The alert and recovery must share an episode. A healthy control with zero interruptions will correctly leave the exercise incomplete. A complete replay verifies the recorded sequence only. A physical outage, restart during outage and phone delivery require separate evidence.

Add `--require-complete` for automated checks. Exit 0 means the sequence qualified, 1 means the tool wrote a report with missing evidence and 2 indicates an input or output error. No external alert is sent. To build a kit from the source tree use `python -I -B experiments/sentinel_pack.py out/field-kit` after creating the parent directory.

## Source tree checks

The question is whether a frozen reading can clear an alarm once the USB cable reconnects. Start with a replay. No real sensor, account, alert topic or MERIT journal is used by the replay.

```powershell
python -I -B experiments/sentinel_loop.py --demo
python -I -B experiments/sentinel_checks.py
```

The test starts separate processes with separate temporary databases. It raises two channel alarms together, loses USB, kills the sender after the display saves a notice, then reopens the monitor. Repeated old values leave the alarms active. A complete newer reading can clear them. The receiver must return an exact stored notice before the sender can mark an uncertain delivery confirmed. A later recovery references the same incident. A second outage opens a new one.

The four crash checks cover the interval after claiming but before sending, after the receiver saves, just before the sender commits confirmation, and after commit. If the receiver has no receipt the queue remains blocked for review. Automatic resend could duplicate a real notification. The simulated receiver supports exact readback. No such guarantee is assumed for ntfy.

## Phone alert preview

The offline reviewer keeps the full notice history. A separate phone preview groups repeated failures into a single episode, even if the monitor restarts. It shows a new high or low alarm for each channel once per episode. It requires two distinct complete healthy source timestamps without a gap or intervening failure to announce recovery. A repeated dashboard refresh cannot supply the second reading. This preview never sends anything or changes confirmation state. The last recorded state can therefore be healthy while the phone preview still shows an open episode.

## Capture on the Pi when someone is present

Copy only `sentinel_capture.py` to a temporary working directory on the Pi. With the local exporter already running, run the following there. It uses only the Python standard library, a fixed loopback GET on port 9105, and a new private temporary file. It never opens the serial port or changes the exporter.

```sh
capture=$(mktemp) && python3 -I -B sentinel_capture.py --pi-local --count 13 > "$capture" && printf '%s\n' "$capture"
```

Thirteen polls spaced 30 seconds apart take about six minutes. Start with an uninterrupted baseline. For a supervised test, use a spare rig or an approved maintenance window. Wait for two source timestamps. If safe, disconnect the **sensor USB** briefly across a poll, reconnect, then allow time for two more distinct readings. Leave the Pi powered. Existing alerts may fire. A fast reconnect may skip the cached reading entirely. Record that case as unobserved.

The reader accepts only temperature in Celsius, relative humidity, the serial connection flag and the last reading time. It recognizes unlabelled metrics or a consistent `node="sentinel-01"` label. Other series are discarded. A failed GET means the exporter was unavailable to this reader. This is independent of Prometheus scrape health. Ambiguous formats produce unknown values. Check the exporter's actual label layout before changing the parser.

## Review a private copy locally

Copy the capture outside the source tree. From the MERIT repository, substitute the actual file path below.

```powershell
Get-Content -LiteralPath "$HOME\Downloads\sentinel.jsonl" | python -I -B experiments/sentinel_loop.py --stdin --now ([DateTimeOffset]::UtcNow.ToUnixTimeSeconds())
```

The output separates the last recorded state from the state at review time. A healthy historical capture can be stale by the time it reaches a laptop. Check the observation flags for a baseline, USB loss, a cached reconnect held stale, a new reading and a second new reading. Investigate any conflict. An advancing scrape clock alone proves no new measurement. The reader uses a shared source timestamp rounded down to seconds. Without individual channel timestamps, a boot ID or a sequence number, it cannot establish whether both channels were actually sampled together or detect identical same-second replays.

The monitor treats a gap longer than 60 seconds between polls or a source reading older than 120 seconds as stale. A missing channel, conflicting sample or lost connection holds prior alarms. A corrected conflict may reopen an alarm after an earlier tentative recovery. Only a complete newer reading can clear it again. Environmental limits are optional via `--temperature-f LOW HIGH` and `--humidity-pct LOW HIGH`. The demo uses illustrative limits only. Review prints counts and the last twelve transitions. It deletes the temporary state at exit. Pending counts describe simulated notices only. Keep data files and databases out of Git.

## Scope

This is a bench test and offline reviewer. Nothing is installed on the Pi, no real notification is sent and no model receives telemetry. A physical capture, an observed notification in a test topic and a separate review of any outbound summary remain independent checks.

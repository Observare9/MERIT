"""Run python -B local_study.py --pairs 5 on Windows with one NVIDIA GPU.

Each pair uses two fresh isolated engines. Each engine handles one startup
echo and one follow-up at the same requested setting. The OS cache can persist.
Memory samples cover the entire host, not this process, and are not peaks.
The engine reports a supported switch, not a verified effective mode.
"""
import argparse
import ctypes
import json
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
import time

import local_engine
import local_probe


MODEL = "qwen3.5:9b"
MODES = ("default", "off")
PHASES = ("first", "follow-up")


def resources():
    """Read host counters only. Require sufficient idle resources before loading."""
    if sys.platform != "win32":
        raise ValueError("Windows memory counters required.")
    # MEMORYSTATUSEX starts with two DWORDs followed by seven DWORDLONGs.
    status = (ctypes.c_ulonglong * 8)()
    status[0] = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise ValueError("Host memory unavailable.")
    binary = Path(os.environ["SystemRoot"]) / "System32" / "nvidia-smi.exe"
    result = subprocess.run(
        [str(binary), "--query-gpu=memory.free,utilization.gpu,temperature.gpu",
         "--format=csv,noheader,nounits"], capture_output=True, text=True,
        check=True, timeout=4, creationflags=subprocess.CREATE_NO_WINDOW)
    if len(result.stdout.splitlines()) != 1:
        raise ValueError("A single GPU is required.")
    free, use, temp = map(float, result.stdout.strip().split(","))
    if not (0 < free and 0 <= use <= 100 and 0 < temp < 150):
        raise ValueError("GPU counters unavailable.")
    return dict(ram_free_mib=status[2] // 2**20, vram_free_mib=int(free),
                gpu_percent=use, gpu_c=temp)


def guard(snapshot, startup, deadline):
    # Leave room for the adapter's 240 s chat timeout, metadata and shutdown.
    if deadline - time.monotonic() < 280:
        raise ValueError("Insufficient time for another request.")
    if snapshot["gpu_c"] >= 75 or snapshot["ram_free_mib"] < (7680 if startup else 2048):
        raise ValueError("Stopped for host memory or temperature.")
    if startup and (snapshot["vram_free_mib"] < 8192 or snapshot["gpu_percent"] > 45):
        raise ValueError("GPU busy or limited free VRAM.")


def summarize(rows):
    if not rows or len(rows) % 4:
        raise ValueError("A complete paired trial is required.")
    result = {}
    for phase in PHASES:
        groups = {mode: [r for r in rows if r["phase"] == phase and r["requested_effort"] == mode]
                  for mode in MODES}
        if any([r["trial"] for r in group] != list(range(1, len(rows)//4 + 1))
               for group in groups.values()):
            raise ValueError("Mismatched pairs.")
        times = {mode: [r["wall_ms"] for r in group] for mode, group in groups.items()}
        differences = [a - b for a, b in zip(times["default"], times["off"])]
        result[phase] = dict(median_ms={k: round(median(v), 3) for k, v in times.items()},
                             median_paired_saving_ms=round(median(differences), 3),
                             off_faster=sum(d > 0 for d in differences),
                             thinking_text_present={k: sum(r["thinking_text_present"] for r in v)
                                                    for k, v in groups.items()})
    return dict(pairs=len(rows)//4, exact_echoes=len(rows), phases=result,
                effective_mode_verified=False, synthetic_only=True)


def study(pairs, emit):
    if type(pairs) is not int or not 1 <= pairs <= 5:
        raise ValueError("Choose 1 to 5 pairs.")
    deadline = time.monotonic() + 720
    if local_engine._session is not None:
        raise ValueError("Run the study in a separate process.")
    rows = []
    expected = None
    for index in range(pairs):
        for mode in MODES[::-1] if index % 2 else MODES:
            before = resources()
            guard(before, True, deadline)
            try:
                probe = local_probe.measure(MODEL, compare=True, same_effort=mode)
                for phase in PHASES:
                    row = next(probe)
                    identity = (row["manifest"], row["model_digest"])
                    if expected is None:
                        expected = identity
                    if (not all(identity) or identity != expected or row["phase"] != phase
                            or row["requested_effort"] != mode or row["echo_verified"] is not True):
                        raise ValueError("Probe identity, order or echo changed.")
                    after = resources()
                    row.update(trial=index + 1, before=before, after=after)
                    rows.append(row)
                    emit(row)
                    if phase == "first":
                        guard(after, False, deadline)
                        before = after
            finally:
                local_engine.close()
            time.sleep(1)  # Allow the previous runner to release memory.
    return summarize(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=int, choices=range(1, 6), default=1)
    args = parser.parse_args()
    completed = []
    def emit(data):
        print(json.dumps(data, allow_nan=False), flush=True)
        if data.get("echo_verified") is True:
            completed.append(data)
    try:
        emit(study(args.pairs, emit))
    except (OSError, subprocess.SubprocessError, KeyError, ValueError) as exc:
        # Exclude unmatched trials from timing comparisons even on interruption.
        n = len(completed) // 4 * 4
        if n:
            emit(dict(summarize(completed[:n]), incomplete=True, excluded_echoes=len(completed)-n))
        reason = str(exc) if isinstance(exc, ValueError) else "Local counters or engine unavailable."
        parser.exit(1, f"Local study incomplete. {reason}\n")


if __name__ == "__main__":
    main()

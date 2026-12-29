"""Windows standalone app window and fixed local origin. No startup task."""
import os
from pathlib import Path
import subprocess
import sys
import desktop
import hermes_link


def app_browser():
    # Only use installed browsers in the Windows program directories.
    for suffix in ("Microsoft/Edge/Application/msedge.exe",
                   "Google/Chrome/Application/chrome.exe"):
        for var in ("ProgramFiles(x86)", "ProgramW6432", "ProgramFiles"):
            root = os.environ.get(var)
            if root and Path(root).is_absolute():
                browser = Path(root) / suffix
                if browser.is_file():
                    return browser
    return None


def show(port):
    if port != desktop.APP_PORT:
        raise desktop.LaunchError("Unexpected MERIT port.")
    state = desktop.running(desktop.DATABASE, port)
    if (not state or not state.get("desktop") or "rooms" not in state
            or state.get("phone") or state.get("connection_mode") == "custom"):
        raise desktop.LaunchError(
            "An incompatible or API-key session is using port 8768. "
            "Quit that MERIT session in Settings, then open MERIT again.")
    browser = app_browser()
    if browser is None:
        desktop._open(port)
        return
    try:
        desktop._remember_address(port)
    except OSError:
        pass
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith(
        ("OPENAI_", "GEMINI_", "ANTHROPIC_", "MERIT_", "HERMES_"))}
    args = [str(browser), "--app="+desktop.origin(port)+"/", "--no-first-run",
            "--no-default-browser-check"]
    subprocess.Popen(args, env=env, cwd=str(browser.parent), close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)


def main():
    hermes_link.take_from_env()
    try:
        desktop.launch(desktop.DATABASE, desktop.APP_PORT, open_window=show)
    except (desktop.LaunchError, OSError, ValueError, desktop.sqlite3.Error) as exc:
        desktop.alert(str(exc) or "Unable to start MERIT.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

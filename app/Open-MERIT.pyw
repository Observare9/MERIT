"""Double-click to open MERIT in your default browser on Windows."""
import sys

sys.dont_write_bytecode = True

try:
    if sys.version_info < (3, 11):
        raise RuntimeError("MERIT requires Python 3.11 or newer.")
    import desktop
except Exception as exc:
    import ctypes
    ctypes.windll.user32.MessageBoxW(
        None, "Could not load MERIT. Extract all files together.\n\n" + str(exc),
        "MERIT", 0x10)
    raise SystemExit(1)

raise SystemExit(desktop.main(graphical=True))

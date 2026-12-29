"""Start a private MERIT desktop session with optional model choices."""
import sys

sys.dont_write_bytecode = True
try:
    if sys.version_info < (3, 11):
        raise ImportError
    from model_setup import main
except Exception:
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(
            None, "Extract all MERIT files together and use Python 3.11 or newer.",
            "MERIT", 0x10)
    raise SystemExit(1)

raise SystemExit(main())

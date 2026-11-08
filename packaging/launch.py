"""Entry point for the packaged Dure.exe."""
import os
import sys
from pathlib import Path

# A windowed .exe has no console: give Python somewhere to write so logging never crashes.
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

# Use the adb that ships with Dure, not whatever happens to be on PATH.
if getattr(sys, "frozen", False):
    tools = Path(sys._MEIPASS) / "platform-tools"
    os.environ["PATH"] = str(tools) + os.pathsep + os.environ.get("PATH", "")



def notify(msg: str) -> None:
    """The windowed exe has no console, so results are shown in a message box."""
    if os.name == "nt" and getattr(sys, "frozen", False):
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, str(msg), "Dure", 0x40)
    else:
        print(msg)


if len(sys.argv) > 1 and sys.argv[1] == "pair":
    from dure.__main__ import default_data_dir  # noqa: E402
    from dure.pair import pair  # noqa: E402
    channel = sys.argv[2] if len(sys.argv) > 2 else ""
    try:
        serial = pair(channel, default_data_dir() / "live", sys.argv[3] if len(sys.argv) > 3 else None)
        notify(f"Paired the {channel} phone ({serial}). You can start Dure now.")
        sys.exit(0)
    except SystemExit as e:
        if e.code not in (0, None):
            notify(e.code if isinstance(e.code, str) else "Pairing failed.")
        raise
    except Exception as e:  # anything unexpected: tell the operator instead of closing silently
        notify(f"Pairing failed: {e}")
        sys.exit(1)

from dure.__main__ import main  # noqa: E402

sys.exit(main())

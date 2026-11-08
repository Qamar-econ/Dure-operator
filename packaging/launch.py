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

from dure.__main__ import main  # noqa: E402

sys.exit(main())

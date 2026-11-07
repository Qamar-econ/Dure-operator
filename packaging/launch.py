"""Entry point for the packaged Dure.exe."""
import os
import sys
from pathlib import Path

# Use the adb that ships with Dure, not whatever happens to be on PATH.
if getattr(sys, "frozen", False):
    tools = Path(sys._MEIPASS) / "platform-tools"
    os.environ["PATH"] = str(tools) + os.pathsep + os.environ.get("PATH", "")

from dure.__main__ import main  # noqa: E402

sys.exit(main())

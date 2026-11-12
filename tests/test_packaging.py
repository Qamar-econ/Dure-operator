"""The Windows build ships every data file the program reads (a missing one fails silently there, e.g. the weather)."""
import fnmatch
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_every_data_file_is_in_the_windows_build():
    spec = (ROOT / "packaging" / "dure.spec").read_text(encoding="utf-8")
    includes = re.findall(r'"([^"]+)"', re.search(r"includes=\[(.*?)\]", spec).group(1))
    pkg = ROOT / "dure"
    missing = []
    for f in pkg.rglob("*"):
        if not f.is_file() or "__pycache__" in f.parts or f.suffix in (".py", ".pyc"):
            continue
        rel = f.relative_to(pkg).as_posix()
        if not any(fnmatch.fnmatch(rel, pat) and rel.count("/") == pat.count("/") for pat in includes):
            missing.append(rel)
    assert not missing, missing


def test_quit_ends_the_process_even_if_a_helper_thread_lingers():
    """Choosing Quit must not leave Dure in the Task Manager: hard_exit ends the process after a short grace."""
    import subprocess, sys, time
    code = ("import threading, time\n"
            "from dure.__main__ import hard_exit\n"
            "threading.Thread(target=lambda: time.sleep(600)).start()      # a helper that would keep the process alive\n"
            "hard_exit(grace=0.5)\n")
    t0 = time.time()
    r = subprocess.run([sys.executable, "-c", code], timeout=20)
    assert r.returncode == 0 and time.time() - t0 < 15

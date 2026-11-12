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

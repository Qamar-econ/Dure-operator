# PyInstaller spec: builds dist/Dure/Dure.exe (one folder, starts fast, no temp extraction).
# Run from the repository root:  pyinstaller packaging/dure.spec
from PyInstaller.utils.hooks import collect_all, collect_data_files

datas = collect_data_files("dure", includes=["web/static/*", "web/fonts/*", "web/katex-LICENSE.txt", "ai/*.json", "ai/samples/*.jpg", "ai/samples/bank/*", "icon.png", "weather_ermera.json"])
binaries, hiddenimports = [], ["dure.brain", "dure.window_api", "dure.ai.planner", "dure.ai.phrase", "dure.web.xlsx", "dure.web.cycle_brief", "uvicorn.logging", "uvicorn.loops.auto", "uvicorn.protocols.http.auto",
                               "uvicorn.lifespan.on", "clr", "webview.platforms.winforms",
                               "webview.platforms.edgechromium"]
import importlib.util
# llama_cpp is optional (Dure reads SMS by rules without it). The window stack (webview with
# pythonnet/clr_loader) is checked after the build by `Dure.exe --check-window`.
for pkg in ("llama_cpp", "onnxruntime", "tokenizers", "pystray", "webview", "pythonnet", "clr_loader", "proxy_tools", "bottle"):
    if importlib.util.find_spec(pkg) is None:
        print(f"[dure] {pkg} not installed: building without it")
        continue
    d, b, h = collect_all(pkg)
    datas += d; binaries += b; hiddenimports += h
# Android platform-tools (adb) are downloaded and checksum-verified by the build workflow.
binaries += [("../build/platform-tools/adb.exe", "platform-tools"),
             ("../build/platform-tools/AdbWinApi.dll", "platform-tools"),
             ("../build/platform-tools/AdbWinUsbApi.dll", "platform-tools")]

# packaging/stubs comes first on the path so the inert diskcache stub replaces the real package.
a = Analysis(["../packaging/launch.py"], pathex=["stubs", ".."], binaries=binaries, datas=datas,
             hiddenimports=hiddenimports, excludes=["tkinter", "matplotlib", "numpy.tests"], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Dure", console=False, icon="dure.ico",
          disable_windowed_traceback=True)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="Dure")

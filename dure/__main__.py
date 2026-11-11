"""Start Dure: `python -m dure` (live) or `python -m dure --demo` (simulated market).

The dashboard is served on 127.0.0.1 only; it is never reachable from another computer.
"""
from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

HOST = "127.0.0.1"


def window_engine():
    """Load the native window library and return it, or raise with the reason.

    Dure needs the Edge WebView2 engine (part of Windows 10/11). The old Internet Explorer engine
    is refused: it cannot run the dashboard and is no longer safe.
    """
    import importlib
    import webview
    guilib = importlib.import_module("webview.guilib")   # `webview.guilib` the attribute is None until start()
    lib = guilib.initialize("edgechromium") if os.name == "nt" else guilib.initialize()
    if os.name == "nt" and getattr(lib, "renderer", "") != "edgechromium":
        raise RuntimeError("Microsoft Edge WebView2 Runtime is not installed")
    return webview


SHOW = [None]          # set while the window exists: brings it back to the front (tray, second launch)


def tray_image():
    from PIL import Image
    f = Path(__file__).with_name("icon.png")
    return Image.open(f) if f.exists() else Image.new("RGBA", (64, 64), (29, 52, 97, 255))


def open_window(url: str, log: Path) -> bool:
    """Show Dure in its own app window. Closing the window only hides it: Dure keeps running in the tray
    (bottom right of the taskbar) with the operator still signed in. 'Quit Dure' in the tray menu ends it.
    Returns False (and records why) if no window can be shown."""
    try:
        webview = window_engine()
        win = webview.create_window("Dure Market Operator", url, width=1440, height=900, min_size=(960, 640), maximized=True)
        state = {"quit": False}
        icon = None
        try:
            import pystray

            def show(*_):
                win.show(); win.restore()

            def quit_(*_):
                state["quit"] = True
                try:
                    icon.stop()
                except Exception:
                    pass
                win.destroy()
            icon = pystray.Icon("Dure", tray_image(), "Dure Market Operator", menu=pystray.Menu(
                pystray.MenuItem("Open Dure", show, default=True), pystray.MenuItem("Quit Dure", quit_)))
            icon.run_detached()
            SHOW[0] = show

            def closing():
                if state["quit"]:
                    return True
                win.hide()
                if not state.get("told"):
                    state["told"] = True
                    try:
                        icon.notify("Dure is still running. Open it again from this icon; choose Quit Dure to stop it.", "Dure")
                    except Exception:
                        pass
                return False
            win.events.closing += closing
        except Exception:           # no tray available: closing the window ends Dure, as before
            SHOW[0] = lambda: (win.show(), win.restore())
        webview.start(gui="edgechromium" if os.name == "nt" else None, private_mode=True)
        if icon:
            try:
                icon.stop()
            except Exception:
                pass
        return True
    except Exception as e:
        import traceback
        try:
            log.write_text(time.strftime("%Y-%m-%d %H:%M:%S ") + traceback.format_exc())
        except OSError:
            pass
        notify(f"Dure could not open its own window ({e}).\n\nIt will open in your web browser instead. "
               f"Details: {log}")
        return False


def ask_running_to_show(data_dir: Path, port: int) -> bool:
    """One Dure at a time: a second launch asks the running Dure to show its window, then exits."""
    import json, urllib.request
    try:
        info = json.loads((data_dir / "instance.json").read_text())
        if info.get("port") != port:
            return False
        req = urllib.request.Request(f"http://{HOST}:{port}/api/window/show", data=b"{}", method="POST",
                                     headers={"x-dure-instance": info["token"], "content-type": "application/json",
                                              "Host": f"{HOST}:{port}"})
        with urllib.request.urlopen(req, timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def notify(msg: str) -> None:
    if os.name == "nt" and getattr(sys, "frozen", False):
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, msg, "Dure", 0x30)
    else:
        print(msg, file=sys.stderr)


def carry_accounts(paths: list[Path]) -> list[dict]:
    """Operator accounts from another Dure database (password hashes only), so one sign-in works in both modes."""
    import sqlite3
    for p in paths:
        if not p.exists():
            continue
        try:
            con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
            con.row_factory = sqlite3.Row
            rows = [dict(r) for r in con.execute("SELECT username, pw_hash, role, created_at FROM users")]
            con.close()
            if rows:
                return rows
        except sqlite3.Error:
            continue
    return []


def default_data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or os.path.join(Path.home(), ".local", "share")
    return Path(base) / "Dure"


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex((HOST, port)) != 0


class OfflineGateway:
    """Used when no phones are configured: nothing is sent, the dashboard shows phones offline."""
    def send(self, channel, phone, text):
        return False

    def receive(self):
        return []

    def status(self):
        return {"sell": {"connected": False, "kind": "not configured"}, "buy": {"connected": False, "kind": "not configured"}}


def load_settings(data: Path, profile: str, demo: bool):
    """This market's settings; a new or untraded market starts from the chosen crop profile, keeping its phones."""
    from .config import Settings
    from .security import restrict_file
    cfg = data / "settings.json"
    settings = Settings.load(cfg, profile)
    if settings.profile != profile and cfg.exists():
        import sqlite3
        dbf = data / ("demo.db" if demo else "dure.db")
        traded = 0
        if not demo and dbf.exists():
            try:
                with sqlite3.connect(dbf) as c:
                    traded = c.execute("SELECT COUNT(*) FROM lots").fetchone()[0]
            except sqlite3.Error:
                traded = 0
        if demo or not traded:
            keep = {"phones": settings.phones, "testphone": settings.testphone, "network": settings.network}
            settings = Settings.for_profile(profile)
            settings.phones, settings.testphone = keep["phones"], keep["testphone"]
            settings.network.enabled = keep["network"].enabled
            settings.save(cfg)
    if not cfg.exists():
        settings.save(cfg)
    restrict_file(cfg)
    return settings


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "pair":
        from .pair import main as pair_main
        return pair_main(sys.argv[2:], default_data_dir() / "live")
    ap = argparse.ArgumentParser(prog="dure")
    ap.add_argument("--data-dir", type=Path, default=default_data_dir())
    ap.add_argument("--port", type=int, default=8710)
    ap.add_argument("--demo", action="store_true", help="run a simulated market with virtual farmers and buyers")
    ap.add_argument("--no-window", action="store_true", help="open in the web browser instead of an app window")
    ap.add_argument("--check-window", action="store_true", help=argparse.SUPPRESS)  # build self-test
    ap.add_argument("--wait-port", action="store_true", help=argparse.SUPPRESS)     # restart after a mode switch
    ap.add_argument("--profile", default="coffee-tl", help="crop profile for a new market: coffee-tl or soy-zm")
    ap.add_argument("--interval", type=float, default=20.0, help="seconds between market steps (live mode)")
    a = ap.parse_args()
    if a.check_window:
        # Used by the build: proves the packaged app can load its window engine, then exits.
        out = a.data_dir / "window-check.txt"
        a.data_dir.mkdir(parents=True, exist_ok=True)
        try:
            window_engine()
            out.write_text("ok")
            return 0
        except Exception:
            import traceback
            out.write_text(traceback.format_exc())
            return 1

    from .config import Settings
    from .security import restrict_file

    live_dir, sim_dir = a.data_dir / "live", a.data_dir / "demo"
    for d in (live_dir, sim_dir):
        d.mkdir(parents=True, exist_ok=True)
    settings = load_settings(live_dir, a.profile, demo=False)
    sim_settings = load_settings(sim_dir, a.profile, demo=True)
    data = live_dir
    url = f"http://{HOST}:{a.port}/"
    if a.wait_port:                       # the previous Dure is closing after an update
        for _ in range(100):
            if port_free(a.port):
                break
            time.sleep(0.2)
    if not port_free(a.port):
        if ask_running_to_show(a.data_dir, a.port):
            return                        # the running Dure came to the front; nothing else to do
        code_file = live_dir / "setup-code.txt"
        if code_file.exists():
            url += f"?setup={code_file.read_text().strip()}"
        print(f"Dure is already running at {url}")
        if a.no_window or not open_window(url, a.data_dir / "window-error.txt"):
            webbrowser.open(url)
        return

    from . import net
    net.configure(settings)
    net.guard()                           # from here on, only this computer and allowed services can be reached
    from .app import Loop, build
    from .clock import Clock
    # ---- the live market: always running
    phones = getattr(settings, "phones", None) or {}
    if phones:
        from .sms.gateway import RelayGateway
        gw = RelayGateway(phones)
        gw.connect()
    else:
        gw = OfflineGateway()
    rt = build(settings, live_dir / "dure.db", Clock(settings.timezone), gw)
    if not phones:
        rt.market.alert("No phones configured. Connect the sell and buy phones to start receiving SMS.", "warn")
    loop = Loop(rt, a.interval)
    loop.start()
    rt.weather = True
    accounts = carry_accounts([live_dir / "dure.db", *sorted(sim_dir.glob("demo*.db"), reverse=True)])
    if not rt.db.val("SELECT COUNT(*) FROM users") and accounts:
        for u in accounts:
            rt.db.x("INSERT OR IGNORE INTO users(username,pw_hash,role,created_at) VALUES(?,?,?,?)",
                    (u["username"], u["pw_hash"], u["role"], u["created_at"]))
    from .web.server import create_app
    live_app = create_app(rt, live_dir, a.port, loop=loop, sim=None, no_window=a.no_window)

    # ---- the simulation: prepared in the background, five past weeks, then live at the operator's pace
    def make_sim(report):
        from .hub import SIM_FARMERS, SIM_WEEKS, sim_start
        from .sim import Simulator
        for old in sorted(sim_dir.glob("demo*.db*")):
            try:
                old.unlink(missing_ok=True)
            except OSError:
                pass
        db_file = sim_dir / "demo.db"
        if db_file.exists():
            db_file = sim_dir / f"demo-{int(time.time())}.db"
        sim = Simulator(seed=7, start=sim_start(), db_path=str(db_file), settings=sim_settings, farmers=SIM_FARMERS,
                        history_weeks=SIM_WEEKS, progress=report)
        tp = sim_settings.testphone or {}
        if tp.get("serial"):
            from .pair import reverse

            def keep_link(serial=tp["serial"], port=a.port):
                while True:                   # re-open the USB link every 15 s: unplug and replug just works
                    reverse(serial, port)
                    time.sleep(15)
            threading.Thread(target=keep_link, daemon=True).start()
        return sim

    from .security import new_token
    live_app.state.instance_token = new_token(24)
    live_app.state.show_window = lambda: SHOW[0] and SHOW[0]()

    def make_sim_app(sim):
        sa = create_app(sim.rt, sim_dir, a.port, loop=None, sim=sim, no_window=a.no_window)
        sa.state.instance_token = live_app.state.instance_token
        sa.state.show_window = live_app.state.show_window
        return sa

    from .hub import Hub
    mode_file = a.data_dir / "mode.txt"
    start_mode = "sim" if a.demo else (mode_file.read_text().strip() if mode_file.exists() else "live")
    if not rt.db.val("SELECT COUNT(*) FROM users"):
        start_mode = "live"               # the first account is made on the live market
    app = Hub(a.port, live_app, rt, make_sim, make_sim_app, start_mode=start_mode, mode_file=mode_file)
    app.warm()
    app.state = live_app.state
    try:
        import json as _json
        inst = a.data_dir / "instance.json"
        inst.write_text(_json.dumps({"port": a.port, "token": live_app.state.instance_token, "pid": os.getpid()}))
        restrict_file(inst)
    except OSError:
        pass
    if rt.db.val("SELECT COUNT(*) FROM users") == 0:
        from .web.server import setup_code
        # A query string survives Windows' browser launch (a #fragment can be dropped). The code is
        # single-use, access logging is off, and the page removes it from the address bar at once.
        url += f"?setup={setup_code(data)}"
    import uvicorn
    config = uvicorn.Config(app, host=HOST, port=a.port, log_level="warning", server_header=False,
                            date_header=False, proxy_headers=False, access_log=False)
    server = uvicorn.Server(config)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    for _ in range(100):
        if not port_free(a.port):
            break
        time.sleep(0.1)

    # pywebview: Dure's own window (Edge WebView2), no browser tabs, extensions or translation bars
    if not a.no_window and open_window(url, a.data_dir / "window-error.txt"):
        server.should_exit = True
        return
    print(f"Dure is running at {url}")
    print("If the browser did not open, copy the whole link above into Chrome or Edge.")
    print("Keep this window open while you use Dure; close it to stop.")
    webbrowser.open(url)
    try:
        while t.is_alive():
            time.sleep(0.5)
    except KeyboardInterrupt:
        server.should_exit = True


if __name__ == "__main__":
    sys.exit(main())

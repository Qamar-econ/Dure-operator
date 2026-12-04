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


def hard_exit(grace: float = 4.0, code: int = 0) -> None:
    """Make sure Dure really ends. Closing the window or choosing Quit must stop the process, but the speech model,
    the phone link and the Edge WebView2 helpers can keep a Windows process alive after the window is gone (the
    Task Manager still lists Dure). Give the clean shutdown a few seconds, then end the process outright; the
    databases commit every change as it is made, so nothing is lost."""
    def kill():
        time.sleep(grace)
        try:
            sys.stdout.flush(); sys.stderr.flush()
        except Exception:
            pass
        os._exit(code)
    threading.Thread(target=kill, daemon=True, name="hard-exit").start()


# Windows files taskbar, tray and notification identity under this id, with the icon of the Start-menu shortcut that carries it
# (packaging/installer.iss). A new id for the new look: notifications no longer show the icon Windows remembered for the old Dure.exe.
APP_ID = "Dure.MarketOperator.3"


def set_app_id() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass


SHOW = [None]          # set while the window exists: brings it back to the front (tray, second launch)


def tray_image():
    from PIL import Image
    f = Path(__file__).with_name("icon.png")
    return Image.open(f) if f.exists() else Image.new("RGBA", (64, 64), (29, 52, 97, 255))


def badge_image(count: int, mode: str):
    """The tray icon with the number of alerts waiting, the way phone apps show unread messages."""
    from PIL import Image, ImageDraw, ImageFont
    im = tray_image().convert("RGBA").resize((64, 64))
    if mode == "sim":                                    # a small blue ring: the simulation is on screen
        ImageDraw.Draw(im).ellipse((1, 1, 62, 62), outline=(63, 112, 200, 255), width=4)
    if count:
        d = ImageDraw.Draw(im)
        txt = "99+" if count > 99 else str(count)
        w = 30 if len(txt) == 1 else 40 if len(txt) == 2 else 50
        d.rounded_rectangle((64 - w, 0, 63, 30), radius=15, fill=(217, 48, 37, 255))
        try:
            font = ImageFont.truetype("segoeuib.ttf", 22)
        except OSError:
            try:
                font = ImageFont.truetype("DejaVuSans-Bold.ttf", 22)
            except OSError:
                font = ImageFont.load_default()
        tb = d.textbbox((0, 0), txt, font=font)
        d.text((64 - w / 2 - (tb[2] - tb[0]) / 2, 15 - (tb[3] - tb[1]) / 2 - tb[1]), txt, fill="white", font=font)
    return im


def open_window(url: str, log: Path, hub=None, data_dir: Path | None = None) -> bool:
    """Show Dure in its own app window. Closing the window only hides it: Dure keeps running in the tray
    (bottom right of the taskbar) with the operator still signed in. The tray icon shows how many alerts wait;
    right-click it for quick actions. 'Quit Dure' ends it. Returns False (and records why) if no window can be shown."""
    try:
        webview = window_engine()
        from .window_api import WindowApi
        win = webview.create_window("Dure Market Operator", url, width=1440, height=900, min_size=(960, 640), maximized=True,
                                    js_api=WindowApi(webview, url))      # pop-out windows (the inbox, a tab) open as windows of this app, not in the browser
        state = {"quit": False, "count": -1, "mode": ""}
        icon = None
        try:
            import pystray

            def show(*_):
                win.show(); win.restore()

            def page(js):
                def run(*_):
                    show()
                    try:
                        win.evaluate_js(js)
                    except Exception:
                        pass
                return run

            def quit_(*_):
                state["quit"] = True
                hard_exit()                       # Quit means quit: nothing may keep the process alive
                try:
                    icon.stop()
                except Exception:
                    pass
                win.destroy()

            def alerts_count() -> int:
                try:
                    return int(hub.rts["live"].db.val("SELECT COUNT(*) FROM approvals WHERE status='pending'") or 0) + (
                        int(hub.rts["sim"].db.val("SELECT COUNT(*) FROM approvals WHERE status='pending'") or 0)
                        if hub.mode == "sim" and hub.rts.get("sim") else 0)
                except Exception:
                    return 0

            def paused() -> bool:
                try:
                    return bool(hub.rts[hub.mode].db.flag("paused"))
                except Exception:
                    return False

            def open_folder(*_):
                if data_dir and os.name == "nt":
                    os.startfile(str(data_dir))           # noqa: the operator's own data folder
            other = lambda: "live market" if hub and hub.mode == "sim" else "simulation"
            menu = pystray.Menu(
                pystray.MenuItem("Open Dure", show, default=True),
                pystray.MenuItem(lambda item: f"Alerts ({alerts_count()})", page("location.hash='#/overview';setTimeout(()=>openTasks&&openTasks(),400)")),
                pystray.MenuItem("Overview", page("location.hash='#/overview'")),
                pystray.MenuItem("Deals", page("location.hash='#/deals'")),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem(lambda item: f"Switch to the {other()}", page("switchModeTo(ST && ST.mode==='sim' ? 'live' : 'sim')"), visible=bool(hub)),
                pystray.MenuItem(lambda item: "Resume the market" if paused() else "Pause the market", page("document.getElementById('pause').click()")),
                pystray.MenuItem("Back up now", page("location.hash='#/settings/safety'")),
                pystray.MenuItem("Open the data folder", open_folder, visible=os.name == "nt"),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Quit Dure", quit_))
            icon = pystray.Icon("Dure", badge_image(0, "live"), "Dure Market Operator", menu=menu)
            icon.run_detached()
            SHOW[0] = show

            def badge_loop():
                while not state["quit"]:
                    n, md = alerts_count(), (hub.mode if hub else "live")
                    if (n, md) != (state["count"], state["mode"]):
                        state["count"], state["mode"] = n, md
                        try:
                            icon.icon = badge_image(n, md)
                            icon.title = f"Dure: {n} alert{'s' if n != 1 else ''} waiting" if n else "Dure Market Operator"
                            icon.update_menu()
                        except Exception:
                            pass
                    time.sleep(3)
            if hub:
                threading.Thread(target=badge_loop, daemon=True).start()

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
        info = json.loads((data_dir / "instance.json").read_text(encoding="utf-8"))
        if info.get("port") != port:
            return False
        req = urllib.request.Request(f"http://{HOST}:{port}/api/window/show", data=b"{}", method="POST",
                                     headers={"x-dure-instance": info["token"], "content-type": "application/json",
                                              "Host": f"{HOST}:{port}"})
        with urllib.request.urlopen(req, timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


_LOCKS: list = []      # held for the life of the process


def take_instance_lock(data_dir: Path) -> bool:
    """One Dure per data folder, decided by the operating system at the very first moment. The port check alone is too late: Dure
    binds its port only after it has loaded its database, so two quick launches both saw the port free and both opened a window
    and a tray icon. A named mutex (Windows) or a file lock (elsewhere) is taken at once and released by the system when the
    process ends, even if it crashes."""
    import hashlib
    data_dir.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        import ctypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateMutexW.restype = ctypes.c_void_p
        name = "Local\\Dure.Operator." + hashlib.sha256(str(data_dir.resolve()).lower().encode()).hexdigest()[:24]
        h = k.CreateMutexW(None, False, name)
        if not h or ctypes.get_last_error() == 183:        # ERROR_ALREADY_EXISTS
            return False
        _LOCKS.append(h)
        return True
    import fcntl
    f = open(data_dir / "dure.lock", "a+")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return False
    _LOCKS.append(f)
    return True


def dure_page_open(port: int) -> bool:
    """Is a Dure page already open on this port? (a second launch must not put another window next to it)"""
    import json, urllib.request
    try:
        with urllib.request.urlopen(urllib.request.Request(f"http://{HOST}:{port}/api/instance", headers={"Host": f"{HOST}:{port}"}), timeout=2) as r:
            return bool(json.loads(r.read().decode()).get("active"))
    except Exception:
        return False


def notify(msg: str) -> None:
    if os.name == "nt" and getattr(sys, "frozen", False):
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, msg, "Dure", 0x30)
    else:
        print(msg, file=sys.stderr)


def carry_accounts(paths: list[Path], key: bytes | None = None) -> list[dict]:
    """Operator accounts from another Dure database (password hashes only), so one sign-in works in both modes."""
    import sqlite3
    from . import vault
    for p in paths:
        if not p.exists():
            continue
        try:
            con = vault.load(p, key)
            rows = [dict(r) for r in con.execute("SELECT username, pw_hash, role, created_at FROM users")]
            con.close()
            if rows:
                return rows
        except (sqlite3.Error, vault.VaultError):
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

    def call(self, channel, phone):
        return "unavailable"

    def status(self):
        return {"sell": {"connected": False, "kind": "not configured"}, "buy": {"connected": False, "kind": "not configured"}}


def load_settings(data: Path, profile: str, demo: bool):
    """This market's settings; a new or untraded market starts from the chosen crop profile, keeping its phones."""
    from .config import Settings
    from .security import restrict_file
    cfg = data / "settings.json"
    settings = Settings.load(cfg, profile)
    if getattr(settings, "migrated_from", ""):
        # Settings from a profile Dure does not ship. The market's records are
        # in another crop or currency, so they are kept aside, not mixed with coffee in dollars; accounts carry over.
        import time as _t
        dbf = data / ("demo.db" if demo else "dure.db")
        if dbf.exists():
            stamp = _t.strftime("%Y%m%d-%H%M%S")
            for suffix in ("", "-wal", "-shm"):
                f = Path(str(dbf) + suffix)
                if f.exists():
                    f.rename(data / f"archive-{settings.migrated_from}-{stamp}.db{suffix}")
        settings.save(cfg)
    if settings.profile != profile and cfg.exists():
        import sqlite3
        dbf = data / ("demo.db" if demo else "dure.db")
        traded = 0
        if not demo and dbf.exists():
            from . import vault
            try:
                traded = vault.load(dbf, vault.get_key(dbf.parent, create=False)).execute("SELECT COUNT(*) FROM lots").fetchone()[0]
            except (sqlite3.Error, vault.VaultError):
                traded = 0
        if demo or not traded:
            keep = {"phones": settings.phones, "testphone": settings.testphone, "network": settings.network}
            settings = Settings.for_profile(profile)
            settings.phones, settings.testphone = keep["phones"], keep["testphone"]
            settings.network.enabled = keep["network"].enabled
            settings.save(cfg)
    if not cfg.exists() or getattr(settings, "rules_reset", False):
        settings.save(cfg)               # also writes the settings version, so the market rules are reset only once
    restrict_file(cfg)
    return settings


def main() -> None:
    set_app_id()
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
    ap.add_argument("--profile", default="coffee-tl", help="crop profile for a new market (only coffee-tl for now)")
    ap.add_argument("--interval", type=float, default=10.0, help="seconds between market steps (live mode)")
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

    # A second Dure on the same data: wait for the first to finish starting, ask it to come to the front, and leave. After an update
    # or a mode switch the previous Dure is closing, so wait for it to let go of the lock instead.
    for i in range(60 if a.wait_port else 1):
        if take_instance_lock(a.data_dir):
            break
        time.sleep(0.5)
    else:
        for _ in range(30):                           # the first one may still be starting: its window-show address appears a moment later
            if ask_running_to_show(a.data_dir, a.port):
                return
            time.sleep(0.5)
        notify("Dure is already running. Find its icon in the taskbar tray (next to the clock) and choose Open Dure.")
        return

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
        if dure_page_open(a.port):
            notify("Dure is already open. Find its window in the taskbar or the tray icon.")
            return                        # one Dure window at a time: do not open a second one on top
        code_file = live_dir / "setup-code.txt"
        if code_file.exists():
            url += f"?setup={code_file.read_text(encoding="utf-8").strip()}"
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
    from . import vault
    rt = build(settings, live_dir / "dure.db", Clock(settings.timezone), gw, key=vault.get_key(live_dir))   # sealed on disk
    if not rt.db.val("SELECT COUNT(*) FROM weeks"):     # a new market starts by planning its first cycle
        rt.db.set_flag("planning", "planned", rt.market.nows())
    if not phones:
        rt.market.alert("No phones configured. Connect the sell and buy phones to start receiving SMS.", "warn")
    loop = Loop(rt, a.interval)
    loop.start()
    rt.weather = True
    accounts = carry_accounts([live_dir / "dure.db", *sorted(sim_dir.glob("demo*.db"), reverse=True),
                               *sorted(live_dir.glob("archive-*.db"), reverse=True)], key=vault.get_key(live_dir))
    if not rt.db.val("SELECT COUNT(*) FROM users") and accounts:
        for u in accounts:
            rt.db.x("INSERT OR IGNORE INTO users(username,pw_hash,role,created_at) VALUES(?,?,?,?)",
                    (u["username"], u["pw_hash"], u["role"], u["created_at"]))
    from .web.server import create_app
    # In a GitHub Codespace the demo is reached through a private forwarded port and nobody can open the data
    # folder to read the setup code, so the first account is made without it. Everywhere else it stays required.
    open_setup = bool(a.demo and a.no_window and os.environ.get("CODESPACES") == "true")
    live_app = create_app(rt, live_dir, a.port, loop=loop, sim=None, no_window=a.no_window, open_setup=open_setup)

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
                        history_weeks=SIM_WEEKS, progress=report, plan_first=True, rescue_trucks=True)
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
        sa = create_app(sim.rt, sim_dir, a.port, loop=None, sim=sim, no_window=a.no_window, open_setup=open_setup)
        sa.state.instance_token = live_app.state.instance_token
        sa.state.show_window = live_app.state.show_window
        return sa

    from .hub import Hub
    mode_file = a.data_dir / "mode.txt"
    start_mode = "sim" if a.demo else (mode_file.read_text(encoding="utf-8").strip() if mode_file.exists() else "live")
    if not rt.db.val("SELECT COUNT(*) FROM users"):
        start_mode = "live"               # the first account is made on the live market
    app = Hub(a.port, live_app, rt, make_sim, make_sim_app, start_mode=start_mode, mode_file=mode_file)
    # the simulation is prepared only when the operator chooses it at sign-in (the preparing screen shows it)
    app.state = live_app.state
    try:
        import json as _json
        inst = a.data_dir / "instance.json"
        inst.write_text(_json.dumps({"port": a.port, "token": live_app.state.instance_token, "pid": os.getpid()}))
        restrict_file(inst)
    except OSError:
        pass
    if rt.db.val("SELECT COUNT(*) FROM users") == 0 and not open_setup:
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
    if not a.no_window and open_window(url, a.data_dir / "window-error.txt", hub=app, data_dir=a.data_dir):
        server.should_exit = True
        loop.stop_flag.set()
        hard_exit(grace=3.0)                  # the window is gone: finish, and end the process even if a helper lingers
        t.join(timeout=2.0)
        try:
            sys.stdout.flush(); sys.stderr.flush()
        except Exception:
            pass
        os._exit(0)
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

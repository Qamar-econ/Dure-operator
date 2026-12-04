"""Windows of their own, opened from inside Dure's app window.

In a browser the dashboard opens a pop-out (the inbox, a tab moved to a second monitor) with window.open. The app window
is a WebView2 control, and window.open there hands the address to the default browser: a second Dure in a browser tab,
signed out. In the app window the page therefore asks this object (pywebview js_api) for a native window instead. The
window is another view of the same WebView2 profile, so the operator stays signed in and the windows share localStorage
(the page's heartbeat between windows) and BroadcastChannel.

Only the methods without a leading underscore are visible to the page. State stays private so pywebview does not walk it.
"""
from __future__ import annotations

import re
import threading
from urllib.parse import urlsplit

_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


class WindowApi:
    def __init__(self, webview, base_url: str):
        self._wv = webview
        self._base = urlsplit(base_url)
        self._wins: dict = {}
        self._lock = threading.Lock()

    def _ours(self, url: str) -> bool:
        u = urlsplit(str(url))
        return u.scheme == self._base.scheme and u.netloc == self._base.netloc and u.scheme in ("http", "https")

    def pop(self, url, name, width=900, height=700, x=None, y=None):
        """Open (or bring forward) a window of its own showing url, which must be on Dure's own address."""
        if not isinstance(name, str) or not _NAME.match(name):
            return {"ok": False, "error": "bad name"}
        if not self._ours(url):
            return {"ok": False, "error": "address not allowed"}
        with self._lock:
            old = self._wins.get(name)
            if old is not None:
                try:
                    old.show(); old.restore()
                    return {"ok": True, "state": "focused"}
                except Exception:
                    self._wins.pop(name, None)
            try:
                w = max(360, min(int(width), 4000)); h = max(300, min(int(height), 3000))
                kw = {}
                if x is not None and y is not None:
                    kw["x"], kw["y"] = int(x), int(y)
                win = self._wv.create_window("Dure · " + name.split("-")[-1].capitalize(), str(url), js_api=self,
                                             width=w, height=h, min_size=(360, 300), **kw)
                win.events.closed += lambda *_: self._forget(name, win)
            except Exception as e:           # nothing opened: the page says so instead of waiting
                return {"ok": False, "error": str(e)[:120]}
            self._wins[name] = win
        return {"ok": True, "state": "opened"}

    def _forget(self, name, win):
        with self._lock:
            if self._wins.get(name) is win:
                self._wins.pop(name, None)

    def is_open(self, name):
        with self._lock:
            return name in self._wins

    def focus(self, name):
        with self._lock:
            win = self._wins.get(name)
        if win is None:
            return False
        try:
            win.show(); win.restore()
            return True
        except Exception:
            return False

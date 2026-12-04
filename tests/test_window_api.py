"""Pop-out windows inside the app window: the native window API (dure/window_api.py)."""
from types import SimpleNamespace

from dure.window_api import WindowApi


class _Event:
    def __init__(self):
        self.fns = []

    def __iadd__(self, fn):
        self.fns.append(fn)
        return self


class _Win:
    def __init__(self, title, url, **kw):
        self.title, self.url, self.kw = title, url, kw
        self.events = SimpleNamespace(closed=_Event())
        self.shown = 0

    def show(self):
        self.shown += 1

    def restore(self):
        pass

    def close(self):
        for f in self.events.closed.fns:
            f()


class _WV:
    def __init__(self):
        self.made = []

    def create_window(self, title, url, **kw):
        w = _Win(title, url, **kw)
        self.made.append(w)
        return w


BASE = "http://127.0.0.1:8765/"


def test_opens_a_window_of_the_app_not_a_browser_tab():
    wv = _WV(); api = WindowApi(wv, BASE)
    r = api.pop("http://127.0.0.1:8765/?win=inbox#/inbox", "dure-inbox-inbox", 440, 800, 1500, 40)
    assert r == {"ok": True, "state": "opened"}
    w = wv.made[0]
    assert w.url.startswith("http://127.0.0.1:8765/?win=inbox") and w.kw["js_api"] is api
    assert (w.kw["width"], w.kw["height"], w.kw["x"], w.kw["y"]) == (440, 800, 1500, 40)
    assert api.is_open("dure-inbox-inbox")


def test_a_second_request_brings_the_same_window_forward():
    wv = _WV(); api = WindowApi(wv, BASE)
    api.pop(BASE + "?win=inbox", "dure-inbox-inbox")
    r = api.pop(BASE + "?win=inbox", "dure-inbox-inbox")
    assert r["state"] == "focused" and len(wv.made) == 1 and wv.made[0].shown == 1
    assert api.focus("dure-inbox-inbox") and not api.focus("nope")


def test_closing_the_window_is_noticed_and_it_can_be_opened_again():
    wv = _WV(); api = WindowApi(wv, BASE)
    api.pop(BASE + "?win=inbox", "dure-inbox-inbox")
    wv.made[0].close()
    assert not api.is_open("dure-inbox-inbox")
    assert api.pop(BASE + "?win=inbox", "dure-inbox-inbox")["state"] == "opened" and len(wv.made) == 2


def test_only_dures_own_address_and_plain_names_are_accepted():
    wv = _WV(); api = WindowApi(wv, BASE)
    for url in ("https://example.com/", "http://127.0.0.1:9999/", "file:///c:/x", "javascript:alert(1)", "http://127.0.0.1:8765.evil.com/"):
        assert api.pop(url, "dure-inbox-inbox")["ok"] is False
    for name in ("", "../x", "Dure Inbox", "a" * 60, None):
        assert api.pop(BASE, name)["ok"] is False
    assert wv.made == []


def test_sizes_are_kept_sane_and_a_failure_is_reported_not_raised():
    wv = _WV(); api = WindowApi(wv, BASE)
    api.pop(BASE, "dure-page-deals", 10, 99999)
    assert (wv.made[0].kw["width"], wv.made[0].kw["height"]) == (360, 3000)

    class _Broken:
        def create_window(self, *a, **k):
            raise RuntimeError("no gui")
    r = WindowApi(_Broken(), BASE).pop(BASE, "dure-page-deals")
    assert r["ok"] is False and "no gui" in r["error"]

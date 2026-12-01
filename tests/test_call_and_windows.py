"""Calling a person from the relay phone, and one Dure window at a time."""
import http.server
import json
import threading

from dure.sms.gateway import RelayGateway, SimGateway
from dure.web.instance import Windows
from tests.test_security import BASE, PORT, login, make   # the same app fixture the attack tests use


# ---------------------------------------------------------------- one window at a time
def test_second_window_is_refused_until_it_takes_over():
    t = [0.0]
    w = Windows(clock=lambda: t[0], stale_after=75)
    assert w.claim("aaaaaaaa")
    assert not w.claim("bbbbbbbb")                  # a second page while the first is alive
    assert w.beat("aaaaaaaa") and not w.beat("bbbbbbbb")
    assert w.active()
    assert w.claim("bbbbbbbb", take=True)           # "Use Dure in this window"
    assert not w.beat("aaaaaaaa")                   # the first one is told it was displaced


def test_reload_and_closing_free_the_claim():
    t = [0.0]
    w = Windows(clock=lambda: t[0], stale_after=75)
    assert w.claim("aaaaaaaa")
    assert w.claim("cccccccc", prev="aaaaaaaa")     # the same tab after a reload: its old id is passed along
    w.release("cccccccc")
    assert not w.active() and w.claim("dddddddd")


def test_a_silent_window_times_out():
    t = [0.0]
    w = Windows(clock=lambda: t[0], stale_after=75)
    w.claim("aaaaaaaa")
    t[0] = 76
    assert not w.active() and w.claim("bbbbbbbb")   # a crashed or sleeping window never locks Dure for good


def test_window_endpoints_need_sign_in_and_validate_ids(tmp_path):
    rt, c, _ = make(tmp_path)
    assert c.post("/api/client/claim", json={"id": "x" * 10}).status_code == 401
    csrf = login(c)
    h = {"X-CSRF": csrf}
    assert c.post("/api/client/claim", json={"id": "bad id!"}, headers=h).status_code == 422
    assert c.post("/api/client/claim", json={"id": "tab-one-0001"}, headers=h).json() == {"owner": True}
    assert c.post("/api/client/claim", json={"id": "tab-two-0002"}, headers=h).json() == {"owner": False}
    assert c.get("/api/instance").json() == {"active": True}
    assert c.post("/api/client/release", json={"id": "tab-one-0001"}, headers=h).status_code == 200
    assert c.get("/api/instance").json() == {"active": False}


# ---------------------------------------------------------------- calling
def test_call_in_the_simulation_is_recorded_not_dialled(tmp_path):
    rt, c, sim = make(tmp_path, sim=True)
    csrf = login(c)
    farmer = next(p for p in sim.people if p.role == "farmer")
    r = c.post(f"/api/people/{farmer.pid}/call", json={}, headers={"X-CSRF": csrf})
    assert r.status_code == 200 and r.json()["status"] == "simulated" and r.json()["channel"] == "sell"
    assert sim.gw.calls and sim.gw.calls[-1][1] == farmer.phone
    assert c.post("/api/people/999999/call", json={}, headers={"X-CSRF": csrf}).status_code == 404
    assert c.post(f"/api/people/{farmer.pid}/call", json={}).status_code in (401, 403)      # no token, no call


def test_call_goes_through_the_relay_phone_and_reports_what_it_did():
    seen = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            n = int(self.headers.get("content-length", 0))
            seen.append((self.path, json.loads(self.rfile.read(n))))
            body = json.dumps({"status": "dialing" if "7100" in seen[-1][1]["to"] else "tap_phone"}).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Dure-Token", "t" * 32); self.end_headers(); self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    gw = RelayGateway({"sell": {"serial": "R58M", "port": srv.server_address[1], "token": "t" * 32}})
    assert gw.call("sell", "+67071000037") == "dialing"
    assert gw.call("sell", "+67080000001") == "tap_phone"
    assert seen[0] == ("/call", {"to": "+67071000037"})
    assert gw.call("buy", "+67071000037") == "unavailable"          # no such phone configured
    srv.shutdown()
    assert gw.call("sell", "+67071000037") == "unavailable" and not gw.connected["sell"]


def test_the_base_gateways_can_say_no():
    assert SimGateway().call("sell", "+1") == "simulated"

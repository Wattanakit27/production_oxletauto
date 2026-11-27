# -*- coding: utf-8 -*-
"""Checks of the server's sign-in and permission rules. Uses a throwaway data folder; touches no real data.
Run:  python test_server.py
"""
import os
import secrets
import tempfile

tmp = tempfile.mkdtemp(prefix="oxlet-test-")
os.environ["OXLET_DATA"] = tmp
os.environ["OXLET_LEAD_PULL"] = "0"

from werkzeug.security import generate_password_hash  # noqa: E402

import app  # noqa: E402
import lead  # noqa: E402

H = {"X-Oxlet": "1"}
results = []


def ck(name, cond):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name)


def client(remote="127.0.0.1"):
    c = app.app.test_client()
    c.environ_base["REMOTE_ADDR"] = remote
    return c


# ---- open mode: no users yet
c = client()
ck("open mode: this computer gets the page", c.get("/").status_code == 200 and b"claude-shim.js" in c.get("/").data)
ck("open mode: this computer is admin", c.get("/api/me").get_json()["role"] == "admin")
ck("open mode: another computer is refused", client("10.0.0.5").get("/api/me").status_code == 401)
ck("open mode: refused when the request came through a proxy", c.get("/api/me", headers={"X-Forwarded-For": "8.8.8.8"}).status_code == 401)
ck("open mode: refused when reached by another host name", c.get("/api/me", headers={"Host": "calendar.example.com"}).status_code == 401)
ck("answers carry the security headers", c.get("/api/me").headers.get("X-Frame-Options") == "DENY" and c.get("/").headers.get("X-Content-Type-Options") == "nosniff")
ck("write without the page's header is refused", c.put("/api/doc/clips/a1", json={"x": 1}).status_code == 400)
ck("set a document", c.put("/api/doc/clips/a1", json={"ch": "A", "n": 1}, headers=H).status_code == 200)
ck("update merges fields", c.patch("/api/doc/clips/a1", json={"n": 2}, headers=H).get_json()["data"] == {"ch": "A", "n": 2})
seq0 = c.get("/api/changes?since=-1").get_json()["seq"]
c.put("/api/doc/lives/l1", json={"d": 1}, headers=H)
ch = c.get("/api/changes?since=%d" % seq0).get_json()
ck("changes report which collection moved", ch["cols"] == ["lives"] and ch["seq"] == seq0 + 1)
ck("list a collection", [d["id"] for d in c.get("/api/col/clips").get_json()["docs"]] == ["a1"])
ck("delete a document", c.delete("/api/doc/clips/a1", headers=H).status_code == 200 and c.get("/api/col/clips").get_json()["docs"] == [])
ck("bad collection or id is not found", c.get("/api/col/Bad-Name").status_code == 404 and c.put("/api/doc/clips/a b", json={}, headers=H).status_code == 404)
ck("a document must be an object", c.put("/api/doc/clips/a2", json=[1, 2], headers=H).status_code == 400)

# ---- with users: generated throwaway passwords
pw = {n: secrets.token_urlsafe(12) for n in ("vera", "eddy", "adam")}
with app.connect() as con:
    for name, role in (("vera", "viewer"), ("eddy", "editor"), ("adam", "admin")):
        con.execute("insert into users(name, role, pwhash) values(?, ?, ?)", (name, role, generate_password_hash(pw[name])))

anon = client("10.0.0.5")
ck("not signed in: page goes to the login form", anon.get("/").status_code == 302 and "/login" in anon.get("/").headers["Location"])
ck("not signed in: data is refused", anon.get("/api/col/clips").status_code == 401 and anon.put("/api/doc/clips/x", json={}, headers=H).status_code == 401)
ck("this computer is no longer admin once users exist", client().get("/api/me").status_code == 401)
ck("wrong password is refused", anon.post("/login", data={"name": "eddy", "password": "nope"}).status_code == 401)


def signed(name):
    cl = client("10.0.0.5")
    r = cl.post("/login", data={"name": name, "password": pw[name]})
    assert r.status_code == 302, r.status_code
    return cl


v, e, a = signed("vera"), signed("eddy"), signed("adam")
ck("viewer reads", v.get("/api/col/lives").status_code == 200)
ck("viewer cannot write", v.put("/api/doc/clips/x", json={"a": 1}, headers=H).status_code == 403 and v.delete("/api/doc/lives/l1", headers=H).status_code == 403)
ck("editor writes clips", e.put("/api/doc/clips/x", json={"a": 1}, headers=H).status_code == 200)
ck("editor cannot change settings", e.put("/api/doc/config/main", json={"channels": []}, headers=H).status_code == 403)
ck("admin changes settings", a.put("/api/doc/config/main", json={"channels": ["A"]}, headers=H).status_code == 200)
ck("export is admin only", e.get("/api/export").status_code == 403 and a.get("/api/export").status_code == 200)
ck("lead pull button is admin only", e.post("/api/lead/pull", headers=H).status_code == 403)
ck("profiles give names for known ids", e.post("/api/profiles", json={"ids": ["u_adam", "u_nobody"]}, headers=H).get_json() == {"u_adam": {"name": "adam"}})
a.get("/logout")
ck("after sign-out data is refused", a.get("/api/col/clips").status_code == 401)
for _ in range(9):
    last = anon.post("/login", data={"name": "eddy", "password": "x"})
ck("repeated wrong passwords are slowed down", last.status_code == 429)

# ---- lead table arithmetic (no database connection)
import datetime  # noqa: E402

prev = {"set": [[""]] * 7, "rep": [["01/11/2026"] + ["5" if i == 1 else "" for i in range(1, 31)]]}
rep, tot = lead.build_rows({1: {"guru": 3, "live_main": 4}, 2: {"boss": 2}}, prev, datetime.date(2026, 11, 2))
ck("lead table: 30 day rows, blank row, total row", len(rep) == 32 and rep[30] == [] and rep[31][0] == "รวมทั้งเดือน")
ck("lead table: day 1 keeps the stored Inbox number and adds up", rep[0][1] == "5" and rep[0][2] == "3" and rep[0][3] == "60%" and rep[0][28] == "3" and rep[0][30] == "7")
ck("lead table: future days are empty", rep[2] == ["03/11/2026"])
ck("lead table: totals", rep[31][28] == "5" and rep[31][30] == "9" and lead.check(rep, datetime.date(2026, 11, 2)) == "")

ok = all(results)
print("\n%d checks, %s" % (len(results), "all passed" if ok else "%d FAILED" % results.count(False)))
raise SystemExit(0 if ok else 1)

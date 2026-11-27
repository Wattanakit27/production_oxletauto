# -*- coding: utf-8 -*-
"""Checks of the Portal link: sign-in with a Portal token, server-to-server calls, the user list from Portal.
Uses a throwaway data folder and a throwaway secret; touches no real data.
Run:  python -X utf8 test_portal.py
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import tempfile
import time

tmp = tempfile.mkdtemp(prefix="oxlet-portal-test-")
SECRET = secrets.token_hex(16)
os.environ.update(OXLET_DATA=tmp, OXLET_LEAD_PULL="0", OXLET_PORTAL_SECRET=SECRET, OXLET_PROXY="1",
                  OXLET_PORTAL_URL="https://portal.example.test")

from werkzeug.security import generate_password_hash  # noqa: E402

import app  # noqa: E402

H = {"X-Oxlet": "1"}
K = {"X-Oxlet": "1", "X-Portal-Key": SECRET}
results = []


def ck(name, cond):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name)


def client(remote="127.0.0.1"):
    c = app.app.test_client()
    c.environ_base["REMOTE_ADDR"] = remote
    return c


def token(u="pim", n="พิม", r="admin", exp=None, j=None, secret=SECRET):
    p = {"u": u, "n": n, "r": r, "exp": int(time.time()) + 120 if exp is None else exp, "j": j or secrets.token_hex(8)}
    b = base64.urlsafe_b64encode(json.dumps(p, ensure_ascii=False, separators=(",", ":")).encode()).rstrip(b"=").decode()
    return b + "." + hmac.new(secret.encode(), b.encode(), hashlib.sha256).hexdigest()


# ---- before anyone signs in
anon = client("10.0.0.5")
ck("no open mode when linked to Portal, even on this computer", client().get("/api/me").status_code == 401)
r = anon.get("/login")
ck("login goes straight to Portal when there are no password accounts",
   r.status_code == 302 and r.headers["Location"] == "https://portal.example.test/content/calendar/")
ck("page without sign-in goes to the login", anon.get("/").status_code == 302)

# ---- server-to-server calls
sys_c = client()
ck("Portal key on the internal port reads data", sys_c.get("/api/col/clips", headers=K).status_code == 200)
ck("Portal key writes a clip", sys_c.put("/api/doc/clips/c1", json={"ch": "ช่อง Guru", "status": "รอลง"}, headers=K).status_code == 200)
ck("Portal key merges fields", sys_c.patch("/api/doc/clips/c1", json={"status": "ลงแล้ว", "ttVideo": "7311"}, headers=K)
   .get_json()["data"] == {"ch": "ช่อง Guru", "status": "ลงแล้ว", "ttVideo": "7311"})
ck("Portal key can change settings (admin)", sys_c.put("/api/doc/config/main", json={"channels": ["A"]}, headers=K).status_code == 200)
ck("wrong key is refused", sys_c.get("/api/col/clips", headers={"X-Portal-Key": "nope"}).status_code == 401)
ck("key through the public proxy is refused",
   sys_c.get("/api/col/clips", headers=dict(K, **{"X-Forwarded-For": "1.2.3.4"})).status_code == 401)
ck("key from another machine is refused", client("10.0.0.9").get("/api/col/clips", headers=K).status_code == 401)
ck("Portal writes still need the page header", sys_c.put("/api/doc/clips/c2", json={}, headers={"X-Portal-Key": SECRET}).status_code == 400)

# ---- user list from Portal
users_body = {"users": [{"u": "pim", "n": "พิม", "r": "admin"}, {"u": "meg", "n": "เมฆ", "r": "editor"}]}
r = sys_c.put("/api/portal/users", json=users_body, headers=K).get_json()
ck("user list adds people", r["added"] == 2 and r["removed"] == 0 and r["total"] == 2)
ck("empty user list is refused (never removes everyone)", sys_c.put("/api/portal/users", json={"users": []}, headers=K).status_code == 400)
ck("user list needs the Portal key", anon.put("/api/portal/users", json=users_body, headers=H).status_code == 401)

# ---- sign in with a Portal token
br = client("10.0.0.5")
r = br.get("/sso?t=" + token("pim", "พิม", "admin"))
ck("valid token signs in", r.status_code == 302 and br.get("/api/me").get_json()["name"] == "พิม")
ck("signed-in person reads data", br.get("/api/col/clips").status_code == 200)
ck("role comes from Portal", br.get("/api/me").get_json()["role"] == "admin")
used = token("meg", "เมฆ", "editor", j="fixednonce")
ck("token for an editor", client("10.0.0.6").get("/sso?t=" + used).status_code == 302)
ck("the same token cannot be used twice", client("10.0.0.7").get("/sso?t=" + used).status_code == 403)
ck("expired token is refused", client().get("/sso?t=" + token(exp=int(time.time()) - 5)).status_code == 403)
ck("token too far in the future is refused", client().get("/sso?t=" + token(exp=int(time.time()) + 3600)).status_code == 403)
ck("token signed with another secret is refused", client().get("/sso?t=" + token(secret="other")).status_code == 403)
ck("unknown role is refused", client().get("/sso?t=" + token(r="owner")).status_code == 403)
ck("garbage token is refused", client().get("/sso?t=abc.def").status_code == 403 and client().get("/sso").status_code == 403)

# ---- names and password login
with app.connect() as con:
    con.execute("insert into users(name, role, pwhash) values(?, ?, ?)", ("ploy", "editor", generate_password_hash("pw-ploy-123")))
page = anon.get("/login").get_data(as_text=True)
ck("with a password account the login page shows both ways", "เข้าด้วยบัญชี Portal" in page and "ploy" in page)
ck("Portal accounts are not offered for password login", "พิม" not in page)
ck("Portal account cannot sign in with a password", anon.post("/login", data={"name": "พิม", "password": ""}).status_code == 401)
c2 = client("10.0.0.8")
c2.get("/sso?t=" + token("ploy_portal", "ploy", "editor"))
ck("a Portal nickname that clashes with an existing name is made unique", c2.get("/api/me").get_json()["name"] == "ploy (ploy_portal)")
prof = br.post("/api/profiles", json={"ids": ["u_พิม", "u_ระบบ (กลุ่ม TIKTOKRER)", "u_nobody"]}, headers=H).get_json()
ck("profiles name Portal people and Portal's automatic jobs",
   prof == {"u_พิม": {"name": "พิม"}, "u_ระบบ (กลุ่ม TIKTOKRER)": {"name": "ระบบ (กลุ่ม TIKTOKRER)"}})

# ---- access removed in Portal ends the session
r = sys_c.put("/api/portal/users", json={"users": [{"u": "pim", "n": "พิม", "r": "editor"}]}, headers=K).get_json()
ck("user list removes people Portal no longer allows", r["removed"] == 2 and r["updated"] == 1)
ck("role change from Portal applies at once", br.get("/api/me").get_json()["role"] == "editor")
ck("removed person's session stops working", c2.get("/api/me").status_code == 401)
ck("password accounts are untouched by the Portal list", any(u["name"] == "ploy" for u in app.users()))
r = sys_c.put("/api/portal/users", json={"users": [{"u": "pim", "n": "พิมพ์", "r": "editor"}]}, headers=K).get_json()
ck("nickname change in Portal renames the account", r["updated"] == 1 and any(u["name"] == "พิมพ์" for u in app.users()))

ok = all(results)
print("\n%d checks, %s" % (len(results), "all passed" if ok else "%d FAILED" % results.count(False)))
raise SystemExit(0 if ok else 1)

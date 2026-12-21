# -*- coding: utf-8 -*-
"""Oxlet Content Calendar - Python server.

Serves the existing single-file page (../index.html) and gives it a small document database of its own
(SQLite) in place of the Claude runtime. The page is not rewritten: static/claude-shim.js provides the same
calls the page already makes (collections, documents, live updates, who is signed in, saving a file).

Run:  python app.py            (http://127.0.0.1:8000, open mode on this computer only until users are added)
See README.md for users, data import, the Lead pull and deployment.
"""
import base64
import datetime
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from pathlib import Path

from flask import Flask, Response, abort, jsonify, redirect, request, send_from_directory, session
from werkzeug.security import check_password_hash

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("OXLET_DATA", HERE / "data"))
DATA.mkdir(parents=True, exist_ok=True)
DB_FILE = DATA / "oxlet.sqlite"
# Optional per-computer settings: data/settings.env with KEY=VALUE lines (e.g. OXLET_PLAN_SCRIPTS=0). Real
# environment variables win. The file lives with the data, so it is not part of the code and is never uploaded.
_settings = DATA / "settings.env"
if _settings.exists():
    for _line in _settings.read_text(encoding="utf-8-sig").splitlines():
        _m = re.match(r"^\s*(OXLET_[A-Z_]+)\s*=\s*(.*?)\s*$", _line)
        if _m:
            os.environ.setdefault(_m.group(1), _m.group(2))
PAGE_FILE = Path(os.environ.get("OXLET_PAGE", HERE.parent / "index.html"))
HOST = os.environ.get("OXLET_HOST", "127.0.0.1")
PORT = int(os.environ.get("OXLET_PORT", "8000"))
BKK = datetime.timezone(datetime.timedelta(hours=7))

COL_RE = re.compile(r"^[a-z]{1,30}$")
ID_RE = re.compile(r"^[A-Za-z0-9_\-.~:@+]{1,200}$")
ADMIN_ONLY = {"config"}                      # same rule as on Claude: everyone reads, only admins write settings
ROLES = ("viewer", "editor", "admin")

# Portal (portal.oxletauto.co.th) link: sign-in with Portal accounts + server-to-server calls from Portal.
# Both are off when OXLET_PORTAL_SECRET is empty. The same secret is CONTENT_CAL_SECRET in Portal's .env.
PORTAL_SECRET = os.environ.get("OXLET_PORTAL_SECRET", "").strip()
PORTAL_URL = os.environ.get("OXLET_PORTAL_URL", "https://portal.oxletauto.co.th").rstrip("/")
PORTAL_SSO = PORTAL_URL + "/content/calendar/"
# Whether this server can read the company car table (car details in the Hook helper). Off on a server linked to
# Portal unless switched on (its database account reads the lead table only); on for a plain local run.
# What the team actually sees is their own choice in settings (config/planhelp): off, formulas only, or with cars.
PLAN_SCRIPTS = os.environ.get("OXLET_PLAN_SCRIPTS", "" if PORTAL_SECRET else "1").strip() == "1"
# Optional key for sending planned sale-channel rows to this server from the computer that makes the plan.
PLAN_KEY = os.environ.get("OXLET_PLAN_KEY", "").strip()
PORTAL_MARK = "!portal:"                     # pwhash of a Portal account: no password, can only come in through /sso
SYSTEM_NAME = "ระบบ (Portal)"
LOOPBACK = ("127.0.0.1", "::1", "::ffff:127.0.0.1")


# ---------------------------------------------------------------- storage
class connect:
    """with connect() as c: ...  commits on success, rolls back on error, and always closes the connection."""

    def __enter__(self):
        self.c = sqlite3.connect(DB_FILE, timeout=15)
        self.c.row_factory = sqlite3.Row
        self.c.execute("pragma journal_mode=wal")
        self.c.execute("pragma synchronous=normal")
        return self.c

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self.c.commit()
            else:
                self.c.rollback()
        finally:
            self.c.close()
        return False


def init_db():
    with connect() as c:
        c.executescript(
            """
            create table if not exists docs(col text not null, id text not null, body text not null,
                                            seq integer not null, updated real not null, primary key(col, id));
            create table if not exists log(seq integer primary key, col text not null, id text not null);
            create table if not exists meta(k text primary key, v text not null);
            create table if not exists users(name text primary key, role text not null, pwhash text not null);
            insert or ignore into meta(k, v) values('seq', '0');
            """
        )


def _next_seq(c, col, doc_id):
    c.execute("update meta set v = cast(v as integer) + 1 where k = 'seq'")
    seq = int(c.execute("select v from meta where k = 'seq'").fetchone()[0])
    c.execute("insert into log(seq, col, id) values(?, ?, ?)", (seq, col, doc_id))
    c.execute("delete from log where seq < ?", (seq - 5000,))
    return seq


def get_doc(col, doc_id):
    with connect() as c:
        r = c.execute("select body from docs where col = ? and id = ?", (col, doc_id)).fetchone()
    return json.loads(r["body"]) if r else None


def set_doc(col, doc_id, data, merge=False):
    """Replace a document, or merge top-level fields into it. Returns the stored document."""
    with connect() as c:
        c.execute("begin immediate")
        if merge:
            r = c.execute("select body from docs where col = ? and id = ?", (col, doc_id)).fetchone()
            cur = json.loads(r["body"]) if r else {}
            cur.update(data)
            data = cur
        seq = _next_seq(c, col, doc_id)
        c.execute(
            "insert into docs(col, id, body, seq, updated) values(?, ?, ?, ?, ?) "
            "on conflict(col, id) do update set body = excluded.body, seq = excluded.seq, updated = excluded.updated",
            (col, doc_id, json.dumps(data, ensure_ascii=False), seq, time.time()),
        )
    return data


def delete_doc(col, doc_id):
    with connect() as c:
        c.execute("begin immediate")
        _next_seq(c, col, doc_id)
        c.execute("delete from docs where col = ? and id = ?", (col, doc_id))
        if col == "clips":                          # remembered so a plan import never brings back a clip the team deleted
            c.execute("insert into meta(k, v) values(?, ?) on conflict(k) do update set v = excluded.v", ("gone:clips:" + doc_id, str(int(time.time()))))


def gone_clips():
    """Ids of clips that were deleted and are not back: remembered deletes, plus older deletes still in the change log."""
    with connect() as c:
        ids = {r[0][len("gone:clips:"):] for r in c.execute("select k from meta where k like 'gone:clips:%'")}
        ids |= {r[0] for r in c.execute("select distinct id from log where col = 'clips'")}
        have = {r[0] for r in c.execute("select id from docs where col = 'clips'")}
    return ids - have


def list_col(col):
    with connect() as c:
        rows = c.execute("select id, body from docs where col = ? order by id", (col,)).fetchall()
        seq = int(c.execute("select v from meta where k = 'seq'").fetchone()[0])
    return [{"id": r["id"], "data": json.loads(r["body"])} for r in rows], seq


def all_docs():
    with connect() as c:
        rows = c.execute("select col, id, body from docs order by col, id").fetchall()
    out = {}
    for r in rows:
        out.setdefault(r["col"], {})[r["id"]] = json.loads(r["body"])
    return out


def users():
    with connect() as c:
        return [dict(r) for r in c.execute("select name, role, pwhash from users order by name")]


def is_portal_user(u):
    return str(u.get("pwhash", "")).startswith(PORTAL_MARK)


def upsert_portal_user(c, username, name, role):
    """Adds or updates the calendar account of one Portal user and returns the name it is shown under.
    The Portal username is the key (kept in pwhash); the shown name is the Portal nickname, made unique if needed."""
    mark = PORTAL_MARK + username
    name = (name or username).strip()[:40] or username[:40]
    taken = {r["name"]: r["pwhash"] for r in c.execute("select name, pwhash from users")}
    if name in taken and taken[name] != mark:
        name = ("%s (%s)" % (name, username))[:60]
    row = c.execute("select name from users where pwhash = ?", (mark,)).fetchone()
    if row:
        c.execute("update users set name = ?, role = ? where pwhash = ?", (name, role, mark))
    else:
        c.execute("insert into users(name, role, pwhash) values(?, ?, ?)", (name, role, mark))
    return name


# ---------------------------------------------------------------- app
init_db()
app = Flask(__name__, static_folder=str(HERE / "static"), static_url_path="/static")
_key = DATA / "secret.key"
if not _key.exists():
    _key.write_text(secrets.token_hex(32), encoding="utf8")
app.secret_key = _key.read_text(encoding="utf8").strip()
app.config.update(
    MAX_CONTENT_LENGTH=4 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("OXLET_HTTPS", "") == "1",
    PERMANENT_SESSION_LIFETIME=datetime.timedelta(days=30),
)


BEHIND_PROXY = os.environ.get("OXLET_PROXY", "") == "1"      # set to 1 when Nginx/Caddy sits in front
PROXY_HEADERS = ("X-Forwarded-For", "X-Real-IP", "Forwarded", "X-Forwarded-Host", "X-Forwarded-Proto")


def client_ip():
    if BEHIND_PROXY:
        xff = request.headers.get("X-Forwarded-For", "")
        if xff:
            return xff.split(",")[-1].strip()            # the address our own proxy saw
    return request.remote_addr or "?"


def is_local():
    """True only for a browser on this very computer talking to the server directly (never through a proxy)."""
    if BEHIND_PROXY or any(request.headers.get(h) for h in PROXY_HEADERS):
        return False
    host = (request.host or "").rsplit(":", 1)[0].strip("[]").lower()
    return request.remote_addr in ("127.0.0.1", "::1", "::ffff:127.0.0.1") and host in ("127.0.0.1", "localhost", "::1")


def portal_call():
    """True for a server-to-server call from Portal: the shared secret, sent straight to this port from the same
    machine (never through the public proxy, which always adds X-Forwarded-For)."""
    key = request.headers.get("X-Portal-Key", "")
    if not PORTAL_SECRET or not key or not hmac.compare_digest(key.encode(), PORTAL_SECRET.encode()):
        return False
    return request.remote_addr in LOOPBACK and not any(request.headers.get(h) for h in PROXY_HEADERS)


def current():
    """Who is making this request, or None. With no users set up yet, this computer itself is the admin."""
    if portal_call():
        return {"name": SYSTEM_NAME, "role": "admin", "system": True}
    all_users = {u["name"]: u for u in users()}
    if not all_users:
        return {"name": "local", "role": "admin"} if is_local() and not PORTAL_SECRET else None
    pu = session.get("pu")                                # Portal account: follow the username, the nickname may change
    if pu:
        u = next((x for x in all_users.values() if x["pwhash"] == PORTAL_MARK + pu), None)
        return {"name": u["name"], "role": u["role"]} if u else None
    name = session.get("user")
    u = all_users.get(name)
    if u and is_portal_user(u):
        return None
    return {"name": u["name"], "role": u["role"]} if u else None


def need(role="viewer"):
    me = current()
    if not me:
        abort(401)
    if ROLES.index(me["role"]) < ROLES.index(role):
        abort(403)
    return me


@app.before_request
def guard_writes():
    # state-changing calls must come from the page's own script (custom header), not from another site's form
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.path.startswith("/api/"):
        if request.headers.get("X-Oxlet") != "1":
            abort(400)


@app.after_request
def security_headers(r):
    r.headers.setdefault("X-Frame-Options", "DENY")
    r.headers.setdefault("X-Content-Type-Options", "nosniff")
    r.headers.setdefault("Referrer-Policy", "same-origin")
    if request.path.startswith("/api/"):
        r.headers["Cache-Control"] = "no-store"
    return r


# home-screen icon: phones fetch these without the login cookie, so they live in /static (public)
ICON_TAGS = ('<link rel="apple-touch-icon" href="/static/icon-180.png"><link rel="icon" type="image/png" href="/static/icon-192.png">'
             '<link rel="manifest" href="/static/app.webmanifest"><meta name="apple-mobile-web-app-title" content="Oxlet Calendar">')
LOGIN_HTML = """<!doctype html><html lang="th"><head><meta charset="utf8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Oxlet Content Calendar</title><style>
body{margin:0;min-height:100vh;display:grid;place-items:center;font-family:"IBM Plex Sans Thai",system-ui,sans-serif;background:linear-gradient(135deg,#efe7ff,#fbf0fb);color:#1d1433}
form{background:#fff;padding:28px;border-radius:20px;box-shadow:0 20px 60px rgba(90,50,170,.18);width:min(360px,calc(100vw - 32px));display:grid;gap:14px}
h1{margin:0;font-size:20px}label{display:grid;gap:6px;font-size:13px;font-weight:600;color:#4a3f63}
select,input{font:inherit;padding:11px 12px;border-radius:12px;border:1px solid #cfc2ee;background:#f3effc}
button{font:inherit;font-weight:700;padding:12px;border:0;border-radius:12px;background:#6d3bdb;color:#fff;cursor:pointer}
.err{color:#e0413a;font-size:13px;margin:0}.note{color:#6b6082;font-size:12.5px;margin:0}</style></head><body>
<form method="post" action="/login"><h1>Oxlet Content Calendar</h1>__MSG____PORTAL____FIELDS__</form></body></html>"""
LOGIN_FIELDS = """<label>ชื่อ<select name="name" required>__OPTS__</select></label>
<label>รหัสผ่าน<input type="password" name="password" required autocomplete="current-password"></label>
<button type="submit">เข้าสู่ระบบ</button>"""
LOGIN_PORTAL = """<a class="portal" href="__URL__">เข้าด้วยบัญชี Portal</a>
<p class="note">ใช้ชื่อและสิทธิ์เดียวกับ Portal (portal.oxletauto.co.th)</p>"""


def password_users():
    return [u for u in users() if not is_portal_user(u)]


def login_page(msg=""):
    esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace('"', "&quot;")
    local = password_users()
    opts = "".join('<option value="%s">%s</option>' % (esc(u["name"]), esc(u["name"])) for u in local)
    portal = LOGIN_PORTAL.replace("__URL__", esc(PORTAL_SSO)) if PORTAL_SECRET else ""
    fields = LOGIN_FIELDS.replace("__OPTS__", opts) if local or not PORTAL_SECRET else ""
    html = LOGIN_HTML.replace("</head>", ICON_TAGS + "</head>").replace("__PORTAL__", portal).replace("__FIELDS__", fields)
    html = html.replace("</style>", ".portal{display:block;text-align:center;text-decoration:none;font-weight:700;padding:12px;"
                        "border-radius:12px;background:#1d1433;color:#fff}</style>")
    return html.replace("__MSG__", '<p class="err">%s</p>' % esc(msg) if msg else "")


_fails = {}                                   # (address, name) -> [count, first_time]
FAIL_MAX, FAIL_WINDOW = 8, 600


@app.route("/login", methods=["GET", "POST"])
def login():
    if PORTAL_SECRET and not password_users():
        # only Portal accounts: go straight to Portal, which signs the person in and sends them back to /sso
        return redirect(PORTAL_SSO) if request.method == "GET" else (login_page("เข้าด้วยบัญชี Portal"), 400)
    if not users():
        return redirect("/") if is_local() else Response(
            "ยังไม่ได้ตั้งผู้ใช้ ให้ผู้ดูแลรัน: python manage.py adduser <ชื่อ> admin", 403, mimetype="text/plain; charset=utf-8")
    if request.method == "GET":
        return login_page()
    name, pw = request.form.get("name", "")[:60], request.form.get("password", "")[:200]
    now, key = time.time(), (client_ip(), name)
    for k in [k for k, v in _fails.items() if now - v[1] > FAIL_WINDOW]:
        _fails.pop(k, None)
    if _fails.get(key, [0, 0])[0] >= FAIL_MAX:
        return login_page("ลองผิดหลายครั้งเกินไป รอ 10 นาทีแล้วลองใหม่"), 429
    u = next((x for x in password_users() if x["name"] == name), None)
    if not u or not check_password_hash(u["pwhash"], pw):
        f = _fails.setdefault(key, [0, now])
        f[0] += 1
        time.sleep(0.4)
        return login_page("ชื่อหรือรหัสผ่านไม่ถูกต้อง"), 401
    _fails.pop(key, None)
    session.clear()
    session["user"] = name
    session.permanent = True
    return redirect("/")


@app.route("/logout")
def logout():
    session.clear()
    if PORTAL_SECRET and not password_users():
        return login_page("ออกจากระบบแล้ว")         # not a redirect: /login would sign the person straight back in
    return redirect("/login")


_sso_used = {}                                # token nonce -> expiry: each Portal link works once


def verify_sso(token):
    """Payload of a Portal sign-in token, or None. Token = base64url(json) + "." + hex HMAC-SHA256 of the first part."""
    if not PORTAL_SECRET or token.count(".") != 1 or len(token) > 2000:
        return None
    b, sig = token.split(".")
    good = hmac.new(PORTAL_SECRET.encode(), b.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig.encode(), good.encode()):
        return None
    try:
        p = json.loads(base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)).decode("utf8"))
    except (ValueError, UnicodeDecodeError):
        return None
    now = time.time()
    if not isinstance(p, dict) or not isinstance(p.get("exp"), int) or not (now <= p["exp"] <= now + 300):
        return None
    if p.get("r") not in ROLES or not str(p.get("u") or "").strip() or not str(p.get("j") or ""):
        return None
    for k in [k for k, exp in _sso_used.items() if exp < now]:
        _sso_used.pop(k, None)
    if p["j"] in _sso_used:
        return None
    _sso_used[p["j"]] = p["exp"]
    return p


@app.route("/sso")
def sso():
    if not PORTAL_SECRET:
        abort(404)
    p = verify_sso(request.args.get("t", ""))
    if not p:
        return login_page("ลิงก์เข้าระบบหมดอายุหรือไม่ถูกต้อง กดเข้าจาก Portal อีกครั้ง"), 403
    username = str(p["u"]).strip()[:150]
    with connect() as c:
        name = upsert_portal_user(c, username, str(p.get("n") or ""), p["r"])
    session.clear()
    session["user"] = name
    session["pu"] = username
    session.permanent = True
    log_line("sso: %s (%s)" % (name, p["r"]))
    return redirect("/")


_page_cache = {"mtime": 0, "html": ""}


@app.route("/")
def page():
    if not current():
        return redirect("/login")
    m = PAGE_FILE.stat().st_mtime
    if _page_cache["mtime"] != m:
        body = PAGE_FILE.read_text(encoding="utf8")
        _page_cache["html"] = (
            '<!doctype html><html lang="th"><head><meta charset="utf8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
            + ICON_TAGS + '<style>html,body{margin:0}</style></head><body>'
            '<script src="/static/claude-shim.js?v=%d"></script>' % int((HERE / "static" / "claude-shim.js").stat().st_mtime)
            + body + "</body></html>"
        )
        _page_cache["mtime"] = m
    r = Response(_page_cache["html"], mimetype="text/html; charset=utf-8")
    r.headers["Cache-Control"] = "no-store"
    return r


@app.route("/data.json")
def legacy_data():
    need()
    return Response(status=204)


@app.route("/favicon.ico")
@app.route("/apple-touch-icon.png")
@app.route("/apple-touch-icon-precomposed.png")
def favicon():
    return send_from_directory(HERE / "static", "icon-180.png", max_age=86400)


# ---------------------------------------------------------------- API
@app.errorhandler(401)
def e401(_):
    return jsonify(error="unauthenticated"), 401


@app.errorhandler(403)
def e403(_):
    return jsonify(error="permission_denied"), 403


@app.route("/api/me")
def api_me():
    me = need()
    return jsonify(id="u_" + me["name"], name=me["name"], role=me["role"], openMode=not users(), planScripts=PLAN_SCRIPTS)


@app.route("/api/profiles", methods=["POST"])
def api_profiles():
    need()
    ids = (request.get_json(silent=True) or {}).get("ids") or []
    names = {"u_" + u["name"]: u["name"] for u in users()}
    names["u_local"] = "local"
    for i in ids:                                         # changes written by Portal's automatic jobs
        if isinstance(i, str) and i.startswith("u_ระบบ") and len(i) <= 80:
            names[i] = i[2:]
    return jsonify({i: {"name": names[i]} for i in ids if i in names})


@app.route("/api/portal/users", methods=["PUT"])
def api_portal_users():
    """Portal sends the full list of people allowed in (same permission as Portal's content tab).
    Listed people are added or updated; Portal accounts no longer listed are removed, which also ends their session."""
    me = need("admin")
    if not me.get("system"):
        abort(403)
    rows = (request.get_json(silent=True) or {}).get("users")
    if not isinstance(rows, list) or not rows or len(rows) > 500:
        return jsonify(error="invalid_argument", msg="users must be a non-empty list"), 400
    keep, added, updated = set(), 0, 0
    with connect() as c:
        c.execute("begin immediate")
        before = {r["pwhash"]: (r["name"], r["role"]) for r in c.execute("select name, role, pwhash from users")}
        for r in rows:
            u = str((r or {}).get("u") or "").strip()[:150]
            role = (r or {}).get("r")
            if not u or role not in ROLES:
                continue
            name = upsert_portal_user(c, u, str(r.get("n") or ""), role)
            keep.add(PORTAL_MARK + u)
            old = before.get(PORTAL_MARK + u)
            added += old is None
            updated += old is not None and old != (name, role)
        gone = [h for h in before if h.startswith(PORTAL_MARK) and h not in keep]
        for h in gone:
            c.execute("delete from users where pwhash = ?", (h,))
    if added or updated or gone:
        log_line("portal users: +%d ~%d -%d" % (added, updated, len(gone)))
    return jsonify(ok=True, added=added, updated=updated, removed=len(gone), total=len(keep))


@app.route("/api/changes")
def api_changes():
    need()
    try:
        since = int(request.args.get("since", "-1"))
    except ValueError:
        since = -1
    with connect() as c:
        seq = int(c.execute("select v from meta where k = 'seq'").fetchone()[0])
        if since < 0 or since >= seq:
            return jsonify(seq=seq, cols=[])
        oldest = c.execute("select min(seq) from log").fetchone()[0]
        if oldest is None or since < oldest - 1:          # too far behind the change log: reload everything
            return jsonify(seq=seq, cols=["*"])
        cols = [r[0] for r in c.execute("select distinct col from log where seq > ?", (since,))]
    return jsonify(seq=seq, cols=cols)


@app.route("/api/col/<col>")
def api_col(col):
    need()
    if not COL_RE.match(col):
        abort(404)
    docs, seq = list_col(col)
    return jsonify(docs=docs, seq=seq)


@app.route("/api/doc/<col>/<doc_id>", methods=["GET", "PUT", "PATCH", "DELETE"])
def api_doc(col, doc_id):
    if not COL_RE.match(col) or not ID_RE.match(doc_id):
        abort(404)
    if request.method == "GET":
        need()
        d = get_doc(col, doc_id)
        return jsonify(exists=d is not None, data=d)
    need("admin" if col in ADMIN_ONLY else "editor")
    if request.method == "DELETE":
        delete_doc(col, doc_id)
        return jsonify(ok=True)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(error="invalid_argument"), 400
    stored = set_doc(col, doc_id, data, merge=request.method == "PATCH")
    return jsonify(ok=True, data=stored)


@app.route("/api/export")
def api_export():
    need("admin")
    name = "oxlet-export-%s.json" % datetime.datetime.now(BKK).strftime("%Y%m%d-%H%M")
    r = Response(json.dumps(all_docs(), ensure_ascii=False, indent=1), mimetype="application/json; charset=utf-8")
    r.headers["Content-Disposition"] = 'attachment; filename="%s"' % name
    return r


# ---- scripts and Hooks for the plan (planscripts.py + templates.json; cars read from the company database)
def _clip_rows():
    docs, _ = list_col("clips")
    # a row without a shoot date yet is placed by its post date
    return [{"id": d["id"], "shoot": d["data"].get("shoot") or d["data"].get("date") or "", "date": d["data"].get("date") or "", "ch": d["data"].get("ch") or "",
             "type": d["data"].get("type") or "", "model": d["data"].get("model") or "", "hook": (d["data"].get("hook") or "")[:200],
             "story": ((d["data"].get("story") or "")[:500] + (" / " + d["data"]["plate"] if d["data"].get("plate") else ""))[:700], "cta": (d["data"].get("cta") or "")[:200], "host": d["data"].get("host") or "",
             "status": d["data"].get("status") or ""} for d in docs]


def plan_mode():
    """off | formula | cars: the admin's choice in settings, never more than this server can do."""
    m = str((get_doc("config", "planhelp") or {}).get("mode") or "off")
    if m == "cars" and not PLAN_SCRIPTS:
        m = "formula"
    return m if m in ("formula", "cars") else "off"


@app.route("/api/planscripts")
def api_planscripts():
    """Hook choices, cars, warnings and scripts for the plan rows shot in one Thursday-to-Wednesday round."""
    need()
    mode = plan_mode()
    if mode == "off":
        return jsonify(error="not_enabled"), 404
    import plan_week
    try:
        day = datetime.date.fromisoformat(request.args.get("day", "")) if request.args.get("day") else datetime.datetime.now(BKK).date()
    except ValueError:
        return jsonify(error="invalid_argument"), 400
    start, end = plan_week.round_of(day)
    channel = request.args.get("ch") or None
    try:
        out = plan_week.build_rows(_clip_rows(), start, end, channel=channel, use_cars=mode == "cars")
    except Exception as e:                               # the company database is unreachable or the .env is missing
        log_line("planscripts error: %s: %s" % (type(e).__name__, e))
        return jsonify(error="unavailable", msg="อ่านข้อมูลรถจากฐานข้อมูลบริษัทไม่ได้"), 503
    out["start"], out["end"], out["mode"] = start.isoformat(), end.isoformat(), mode
    return jsonify(out)


@app.route("/api/plan/import", methods=["POST"])
def api_plan_import():
    """Puts planned sale-channel rows on the calendar. Allowed for a signed-in admin (uploading the plan file) or a
    caller that sends the plan key. Rows the team has touched are never changed; Hook and CTA are never written."""
    key = request.headers.get("X-Oxlet-Plan-Key", "")
    if PLAN_KEY and key and hmac.compare_digest(key.encode(), PLAN_KEY.encode()):
        by = "u_planner"
    else:
        by = "u_" + need("admin")["name"]
    import plan_rows
    try:
        channel, rows = plan_rows.clean(request.get_json(silent=True), (get_doc("config", "main") or {}).get("channels") or [])
    except ValueError as e:
        return jsonify(error="invalid_argument", msg=str(e)), 400
    have = {d["id"]: d["data"] for d in list_col("clips")[0]}
    added, refreshed, kept = plan_rows.apply(rows, channel, have, set_doc, datetime.datetime.now(BKK).date().isoformat(), by)
    log_line("plan import by %s: %d rows, added %d, refreshed %d, left %d" % (by, len(rows), added, refreshed, kept))
    return jsonify(ok=True, rows=len(rows), added=added, refreshed=refreshed, kept=kept)


FILL_FIELDS = {"hook": 600, "cta": 600}              # the only fields this feature may write; never story/model/shoot/status


@app.route("/api/planfill/<doc_id>", methods=["POST"])
def api_planfill(doc_id):
    """Sets a clip's Hook or CTA only while it still holds what the page saw (empty when filling, the filled text
    when undoing). Everything else in the row, the Story above all, is left untouched."""
    me = need("editor")
    if not ID_RE.match(doc_id):
        abort(404)
    j = request.get_json(silent=True) or {}
    field, value, expect = j.get("field"), j.get("value"), j.get("expect", "")
    if field not in FILL_FIELDS or not isinstance(value, str) or not isinstance(expect, str) or len(value) > FILL_FIELDS[field]:
        return jsonify(error="invalid_argument"), 400
    with connect() as c:
        c.execute("begin immediate")
        r = c.execute("select body from docs where col = 'clips' and id = ?", (doc_id,)).fetchone()
        if not r:
            return jsonify(error="not_found"), 404
        cur = json.loads(r["body"])
        if (cur.get(field) or "").strip() != expect.strip():
            return jsonify(error="changed", current=cur.get(field) or ""), 409
        cur[field] = value
        cur["updatedAt"], cur["updatedBy"] = int(time.time() * 1000), "u_" + me["name"]
        seq = _next_seq(c, "clips", doc_id)
        c.execute("update docs set body = ?, seq = ?, updated = ? where col = 'clips' and id = ?",
                  (json.dumps(cur, ensure_ascii=False), seq, time.time(), doc_id))
    return jsonify(ok=True, data=cur)


@app.route("/api/lead/pull", methods=["POST"])
def api_lead_pull():
    need("admin")
    return jsonify(run_lead_pull())


# ---------------------------------------------------------------- background jobs
def log_line(text):
    with open(DATA / "server.log", "a", encoding="utf8") as f:
        f.write("%s %s\n" % (datetime.datetime.now(BKK).strftime("%Y-%m-%d %H:%M:%S"), text))


_lead_lock = threading.Lock()


def run_lead_pull():
    """Reads this month's leads from the company database (read-only) and stores them for the Dashboard."""
    if not _lead_lock.acquire(blocking=False):
        return {"ok": False, "msg": "กำลังดึงอยู่แล้ว"}
    try:
        import lead
        msg = lead.pull(get_doc, set_doc)
        res = {"ok": msg.startswith(("OK", "SKIP")), "msg": msg}
    except Exception as e:                               # never let a pull problem take the site down
        res = {"ok": False, "msg": "ERROR %s: %s" % (type(e).__name__, e)}
    finally:
        _lead_lock.release()
    log_line("lead pull: " + res["msg"])
    try:
        set_doc("sync", "leadjob", {"at": int(time.time() * 1000), "ok": res["ok"], "msg": res["msg"][:300]})
    except Exception:
        pass
    return res


def run_photoq_pull():
    """รถรอถ่ายรูป: reads the stock's photo counts from the company database (read-only)."""
    try:
        import photoq
        msg = photoq.pull(set_doc, get_doc=get_doc)
    except Exception as e:
        msg = "ERROR %s: %s" % (type(e).__name__, e)
    log_line("photo queue: " + msg)
    return {"ok": msg.startswith("OK"), "msg": msg}


@app.route("/api/photoq/pull", methods=["POST"])
def api_photoq_pull():
    need("editor")
    return jsonify(run_photoq_pull())


def backup_now():
    """One copy of the whole database per day in data/backups (kept 60 days)."""
    d = DATA / "backups"
    d.mkdir(exist_ok=True)
    target = d / ("oxlet-%s.sqlite" % datetime.datetime.now(BKK).strftime("%Y%m%d"))
    if target.exists():
        return False
    src = sqlite3.connect(DB_FILE)
    dst = sqlite3.connect(target)
    with dst:
        src.backup(dst)
    dst.close()
    src.close()
    old = sorted(d.glob("oxlet-*.sqlite"))[:-60]
    for f in old:
        f.unlink()
    log_line("backup written: " + target.name)
    return True


def jobs():
    last_slot = None
    while True:
        try:
            now = datetime.datetime.now(BKK)
            backup_now()
            slot = (now.date(), now.hour, now.minute // 30)
            # every half hour from 08:00 to 23:30 Bangkok time, like the old scheduled task
            if os.environ.get("OXLET_LEAD_PULL", "1") == "1" and 8 <= now.hour <= 23 and slot != last_slot and now.minute % 30 < 5:
                last_slot = slot
                run_lead_pull()
                if os.environ.get("OXLET_PHOTOQ_DB", "1") == "1":   # reads public.oxletcal_photo_queue() (made for this by SaleForce)
                    run_photoq_pull()
        except Exception as e:
            log_line("job error: %s: %s" % (type(e).__name__, e))
        time.sleep(60)


def main():
    if (BEHIND_PROXY or HOST not in ("127.0.0.1", "localhost", "::1")) and not users() and not PORTAL_SECRET:
        raise SystemExit("ยังไม่มีผู้ใช้ จึงเปิดให้เครื่องอื่นเข้าไม่ได้ ให้รันก่อน: python manage.py adduser <ชื่อ> admin")
    threading.Thread(target=jobs, daemon=True).start()
    print("Oxlet Content Calendar: http://%s:%d  (data: %s)" % (HOST, PORT, DATA))
    try:
        from waitress import serve
        serve(app, host=HOST, port=PORT, threads=8)
    except ImportError:
        app.run(host=HOST, port=PORT, threaded=True, debug=False)


if __name__ == "__main__":
    main()

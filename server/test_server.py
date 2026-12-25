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
# ---- scripts and Hooks for the plan (made-up cars from a file; no company database)
import datetime as _dt  # noqa: E402
import json as _json  # noqa: E402

_today = _dt.date.today()
_thu = _today - _dt.timedelta(days=(_today.weekday() - 3) % 7) + _dt.timedelta(days=7)
_fx = os.path.join(tmp, "cars.json")
_json.dump({"carsAt": "2026-12-01T09:00:00", "cars": {
    "1กก1001": {"plate": "1กก1001", "name": "(B) Honda City 1.0 5Dr Turbo SV 2021 (T)", "year": 2021, "color": "เทา", "km": 68000, "stage": "show", "status": "active", "dateIn": "2026-07-08", "price": 549000, "was": None},
    "1กก1003": {"plate": "1กก1003", "name": "(A) Honda City 1.0 5Dr Turbo SV 2022", "year": 2022, "color": "ดำ", "km": 60700, "stage": "reserve", "status": "active", "dateIn": "2026-11-01", "price": 449000, "was": None},
    "1กก1004": {"plate": "1กก1004", "name": "(A) Honda City 1.0 5Dr Turbo RS 2023", "year": 2023, "color": "แดง", "km": 21000, "stage": "show", "status": "active", "dateIn": "2026-09-01", "price": 599000, "was": None}}},
    open(_fx, "w", encoding="utf8"), ensure_ascii=False)
os.environ["OXLET_CARS_FIXTURE"] = _fx
STORY = "1กก1001 ของแต่ง / 1กก1003 ไมล์น้อย"
e.put("/api/doc/clips/row1", json={"ch": "ช่องขายบอส", "type": "ขาย", "model": "City 5 ประตู", "hook": "", "story": STORY, "cta": "", "host": "แซน", "status": "รอถ่าย", "shoot": _thu.isoformat()}, headers=H)
ck("helper is off until an admin chooses it", v.get("/api/planscripts?day=" + _thu.isoformat()).status_code == 404)
ck("only an admin may choose", e.put("/api/doc/config/planhelp", json={"mode": "formula"}, headers=H).status_code == 403)
a.put("/api/doc/config/planhelp", json={"mode": "formula"}, headers=H)
fo = v.get("/api/planscripts?day=" + _thu.isoformat()).get_json()
fi = next(i for i in fo["items"] if i["planId"] == "row1")
ck("formulas only: Hooks, CTA and script without any car data", fo["mode"] == "formula" and len(fi["hooks"]) == 3 and fi["cars"] == [] and fo["carCount"] == 0 and len(fi["script"]) >= 4 and "City 5 ประตู" in fi["cta"])
a.put("/api/doc/config/planhelp", json={"mode": "cars"}, headers=H)
ps = v.get("/api/planscripts?day=" + _thu.isoformat()).get_json()
it = next(i for i in ps["items"] if i["planId"] == "row1")
ck("plan scripts: round is Thursday to Wednesday", ps["start"] == _thu.isoformat() and ps["end"] == (_thu + _dt.timedelta(days=6)).isoformat())
ck("plan scripts: three Hook choices with the model name, no polite particle at the end", len(it["hooks"]) == 3 and "City 5 ประตู" in it["hooks"][0]["say"]
   and not any(h["say"].rstrip().endswith(("ครับ", "ค่ะ", "คะ")) for h in it["hooks"]) and not any(w in r["say"] for r in it["script"] for w in ("ครับ", "ค่ะ")))
ck("plan scripts: cars read from the Story plates, reserved car swapped for a ready one", [c["plate"] for c in it["cars"]] == ["1กก1001", "1กก1004"] and "1กก1003" in it["cars"][1]["swap"])
ck("plan scripts: car facts come from the car data", it["cars"][0]["price"] == 549000 and it["cars"][0]["km"] == 68000 and it["cars"][0]["grade"] == "B")
ck("fill: viewer may not", v.post("/api/planfill/row1", json={"field": "hook", "value": "x", "expect": ""}, headers=H).status_code == 403)
ck("fill: only Hook and CTA, never Story", e.post("/api/planfill/row1", json={"field": "story", "value": "x", "expect": STORY}, headers=H).status_code == 400)
ck("fill: empty Hook is filled", e.post("/api/planfill/row1", json={"field": "hook", "value": it["hooks"][0]["say"], "expect": ""}, headers=H).status_code == 200)
row = e.get("/api/doc/clips/row1").get_json()["data"]
ck("fill: nothing else in the row changed", row["hook"] == it["hooks"][0]["say"] and row["story"] == STORY and row["model"] == "City 5 ประตู" and row["status"] == "รอถ่าย" and row["updatedBy"] == "u_eddy")
ck("fill: a Hook that is no longer empty is never overwritten", e.post("/api/planfill/row1", json={"field": "hook", "value": "another", "expect": ""}, headers=H).status_code == 409 and e.get("/api/doc/clips/row1").get_json()["data"]["hook"] == it["hooks"][0]["say"])
ck("undo: clears only while the text is still the one that was filled", e.post("/api/planfill/row1", json={"field": "hook", "value": "", "expect": "something else"}, headers=H).status_code == 409 and e.post("/api/planfill/row1", json={"field": "hook", "value": "", "expect": it["hooks"][0]["say"]}, headers=H).status_code == 200 and e.get("/api/doc/clips/row1").get_json()["data"]["hook"] == "")
e.put("/api/doc/clips/row2", json={"ch": "ช่องขายบอส", "type": "ขาย", "model": "City 5 ประตู", "plate": "1กก1001, 1กก1004", "hook": "", "story": "", "cta": "", "host": "", "status": "รอถ่าย", "date": (_thu + _dt.timedelta(days=2)).isoformat(), "shoot": ""}, headers=H)
_it2 = next(i for i in v.get("/api/planscripts?day=" + _thu.isoformat()).get_json()["items"] if i["planId"] == "row2")
ck("plan scripts: plates are also read from the plate field, and a row without a shoot day uses its post day", [c["plate"] for c in _it2["cars"]] == ["1กก1001", "1กก1004"])
ck("fill: unknown row", e.post("/api/planfill/nope", json={"field": "hook", "value": "x", "expect": ""}, headers=H).status_code == 404)
ck("plan scripts: a round with no rows is simply empty", v.get("/api/planscripts?day=2030-01-03").get_json()["items"] == [])

# ---- planned sale-channel rows sent to the web (admin upload or plan key)
_d1, _d2 = _thu.isoformat(), (_thu + _dt.timedelta(days=1)).isoformat()
_rid = lambda d, i: "s%s%s-%d" % (d[5:7], d[8:10], i)
PLAN = {"channel": "A", "rows": [
    {"id": _rid(_d1, 0), "date": _d1, "type": "ขาย", "model": "Mazda3", "plate": "1กก1001, 1กก1004", "story": "", "note": "n", "count": 3},
    {"id": _rid(_d2, 1), "date": _d2, "type": "ไฟแนนซ์", "model": "Civic FE", "plate": "", "story": "", "note": "n", "count": None}]}
ck("plan import: editor may not", e.post("/api/plan/import", json=PLAN, headers=H).status_code == 403)
r = a.post("/api/plan/import", json=PLAN, headers=H).get_json()
ck("plan import: admin adds the rows", r["added"] == 2 and r["refreshed"] == 0 and a.get("/api/doc/clips/" + _rid(_d1, 0)).get_json()["data"]["plate"] == "1กก1001, 1กก1004")
row = a.get("/api/doc/clips/" + _rid(_d1, 0)).get_json()["data"]
ck("plan import: rows are post-dated, waiting to shoot, Hook and CTA empty", row["date"] == _d1 and row["status"] == "รอถ่าย" and row["hook"] == "" and row["cta"] == "" and row["story"] == "" and row["count"] == 3 and row["ch"] == "A")
ck("plan import: same plan again changes nothing", a.post("/api/plan/import", json=PLAN, headers=H).get_json() == {"ok": True, "rows": 2, "added": 0, "refreshed": 0, "kept": 0})
PLAN2 = _json.loads(_json.dumps(PLAN)); PLAN2["rows"][0].update(model="City 5 ประตู", plate="2ขข2001"); PLAN2["rows"][1]["model"] = "Fortuner"
e.post("/api/planfill/" + _rid(_d2, 1), json={"field": "hook", "value": "ทีมเลือก Hook แล้ว", "expect": ""}, headers=H)
r = a.post("/api/plan/import", json=PLAN2, headers=H).get_json()
ck("plan import: an untouched row is refreshed, a row with a Hook is left alone", r["refreshed"] == 1 and r["kept"] == 1
   and a.get("/api/doc/clips/" + _rid(_d1, 0)).get_json()["data"]["model"] == "City 5 ประตู" and a.get("/api/doc/clips/" + _rid(_d2, 1)).get_json()["data"]["model"] == "Civic FE")
PLAN3 = _json.loads(_json.dumps(PLAN2)); PLAN3["rows"][0].update(model="Yaris Ativ", note="n3")
r = a.post("/api/plan/import", json=PLAN3, headers=H).get_json()
ck("plan import: the planner's own note follows the plan", r["refreshed"] == 1 and a.get("/api/doc/clips/" + _rid(_d1, 0)).get_json()["data"]["note"] == "n3")
e.patch("/api/doc/clips/" + _rid(_d1, 0), json={"note": "ทีมพิมพ์เอง"}, headers=H)
r = a.post("/api/plan/import", json=PLAN2, headers=H).get_json()
row = a.get("/api/doc/clips/" + _rid(_d1, 0)).get_json()["data"]
ck("plan import: a note the team typed is kept when the row is refreshed", r["refreshed"] == 1 and row["model"] == "City 5 ประตู" and row["note"] == "ทีมพิมพ์เอง")
import plan_rows as _pr
_got = {}
_pr.apply([dict(PLAN["rows"][0], model="Jazz")], "A", {PLAN["rows"][0]["id"]: {"ch": "A", "type": "ขาย", "model": "Mazda3", "plate": "1กก1001, 1กก1004", "story": "", "hook": "",
          "status": "รอถ่าย", "date": "9999-01-01", "note": "เลือกจากชีท Monitor: เก่า"}}, lambda c, i, d, m=False: _got.update(d), "2000-01-01")
ck("plan import: an older row's planner note is still replaced", _got.get("note") == "n" and _got.get("model") == "Jazz")
_got = {}
_pr.apply([dict(PLAN["rows"][0], model="Jazz")], "A", {PLAN["rows"][0]["id"]: {"ch": "A", "type": "ขาย", "model": "Mazda3", "plate": "1กก1001, 1กก1004", "story": "", "hook": "",
          "status": "รอถ่าย", "date": "9999-01-01", "note": "นัดถ่ายบ่าย"}}, lambda c, i, d, m=False: _got.update(d), "2000-01-01")
ck("plan import: an older row's team note is kept", "note" not in _got and _got.get("model") == "Jazz")
e.patch("/api/doc/clips/" + _rid(_d1, 0), json={"plate": "9ทท9999"}, headers=H)
r = a.post("/api/plan/import", json=PLAN, headers=H).get_json()
ck("plan import: a row whose plates the team edited is left alone", r["kept"] == 2 and a.get("/api/doc/clips/" + _rid(_d1, 0)).get_json()["data"]["plate"] == "9ทท9999")
# ---- month plan (every channel, shoot dates), applied by manage.py import-plans
_m = _d1[:7]
_mid = lambda d, i: "m%s%s-%d" % (d[5:7], d[8:10], i)
MP = {"month": _m, "rows": [{"id": _mid(_d1, 0), "shoot": _d1, "ch": "A", "type": "ขาย", "model": "Jazz", "plate": "1กก1, 2ขข2, 3คค3", "note": "n", "host": "แซน", "count": 3},
                            {"id": _mid(_d1, 1), "date": _d1, "ch": "A", "type": "ขายป้ายทะเบียน", "model": "", "plate": "", "note": "", "host": "", "count": None}],
      "lives": [{"date": _d1, "ch": "A", "model": "Jazz", "note": "ไลฟ์"}]}
if _d2[:7] == _m:
    _sdb = lambda: ({d["id"]: d["data"] for d in app.list_col("clips")[0]}, {d["id"]: d["data"] for d in app.list_col("lives")[0]})
    _run = lambda P, today="2000-01-01": _pr.apply_month(*(_pr.clean_month(P, ["A", "B"]) + _sdb() + (app.set_doc, app.delete_doc, today)))
    app.set_doc("clips", "s%s%s-7" % (_d1[5:7], _d1[8:10]), {"ch": "A", "type": "ขาย", "model": "Old", "plate": "", "story": "", "hook": "", "status": "รอถ่าย", "date": _d1,
                                                              "auto": {"type": "ขาย", "model": "Old", "plate": "", "story": ""}})
    _before = len(app.list_col("clips")[0])
    r = _run(MP)
    row = app.get_doc("clips", _mid(_d1, 0))
    ck("month plan: rows added with shoot date, no post date, plates in the plate field", r[0] == 2 and row["shoot"] == _d1 and row["date"] == "" and row["plate"] == "1กก1, 2ขข2, 3คค3" and row["count"] == 3 and row["host"] == "แซน" and row["hook"] == "")
    ck("month plan: a row planned by post date gets the post date and no shoot date", app.get_doc("clips", _mid(_d1, 1))["date"] == _d1 and app.get_doc("clips", _mid(_d1, 1))["shoot"] == "")
    ck("month plan: untouched old round rows of the month are removed, touched ones stay", r[3] >= 1 and app.get_doc("clips", "s%s%s-7" % (_d1[5:7], _d1[8:10])) is None
       and app.get_doc("clips", _rid(_d2, 1)) is not None)
    ck("month plan: the live is added once", r[4] == 1 and _run(MP)[4] == 0 and _run(MP)[:2] == (0, 0))
    MP2 = _json.loads(_json.dumps(MP)); MP2["rows"][0].update(model="City", plate="9ทท9"); MP2["rows"].pop()
    app.set_doc("clips", _mid(_d1, 1), {"hook": "ทีมใส่แล้ว"}, True)
    r = _run(MP2)
    ck("month plan: an untouched row follows the new plan; a row with a Hook that left the plan stays", r[1] == 1 and app.get_doc("clips", _mid(_d1, 0))["model"] == "City" and app.get_doc("clips", _mid(_d1, 1)) is not None)
    app.set_doc("clips", _mid(_d1, 0), {"plate": "ทีมแก้"}, True)
    ck("month plan: a row the team edited is left alone", _run(MP)[2] >= 1 and app.get_doc("clips", _mid(_d1, 0))["plate"] == "ทีมแก้")
    ck("month plan: a row whose shoot day has passed is left alone", _run(MP2, "9999-01-01")[1] == 0)
    MP3 = _json.loads(_json.dumps(MP)); MP3["rows"] = [{"id": _mid(_d1, 5), "date": _d1, "ch": "B", "type": "x", "model": "", "plate": "", "note": "", "host": "", "count": None}]
    app.set_doc("clips", _mid(_d1, 5), {"ch": "A", "type": "ขาย", "model": "Old", "plate": "", "story": "", "hook": "", "status": "รอถ่าย", "shoot": _d1, "date": "", "note": "ทีมจด",
                                        "auto": {"type": "ขาย", "model": "Old", "plate": "", "story": "", "note": "n"}})
    _run(MP3); row = app.get_doc("clips", _mid(_d1, 5))
    ck("month plan: the planner's own row follows a new plan fully (channel, dates) and keeps the team's note", row["ch"] == "B" and row["date"] == _d1 and row["shoot"] == "" and row["note"] == "ทีมจด")
    MP4 = _json.loads(_json.dumps(MP3)); MP4["rows"][0].update(hook="ฮุคแผน", story="เรื่องแผน", cta="CTA แผน")
    _run(MP4); row = app.get_doc("clips", _mid(_d1, 5))
    ck("month plan: hook / story / CTA from the plan go into their fields", (row["hook"], row["story"], row["cta"]) == ("ฮุคแผน", "เรื่องแผน", "CTA แผน"))
    MP4["rows"][0].update(hook="ฮุคใหม่")
    ck("month plan: a row with only the planner's hook still follows a newer plan", _run(MP4)[1] == 1 and app.get_doc("clips", _mid(_d1, 5))["hook"] == "ฮุคใหม่")
    app.set_doc("clips", _mid(_d1, 5), {"review": "more"}, True)
    MP4["rows"][0].update(hook="ฮุครอบสาม")
    ck("month plan: a refreshed row keeps the team's review mark", _run(MP4)[1] == 1 and app.get_doc("clips", _mid(_d1, 5)).get("review") == "more")
    app.set_doc("clips", _mid(_d1, 5), {"hook": "ทีมแก้ฮุค"}, True)
    MP4["rows"][0].update(hook="ฮุคอีกแบบ")
    ck("month plan: a hook the team changed is left alone", _run(MP4)[1] == 0 and app.get_doc("clips", _mid(_d1, 5))["hook"] == "ทีมแก้ฮุค")
    app.delete_doc("clips", _mid(_d1, 5))
    try:
        _pr.clean_month(dict(MP, rows=[dict(MP["rows"][0], date=_d1)]), ["A", "B"]); ck("month plan: a row with both dates is refused", False)
    except ValueError:
        ck("month plan: a row with both dates is refused", True)
    for _bad in (dict(MP, month="x"), dict(MP, rows=[dict(MP["rows"][0], ch="ไม่มี")]), dict(MP, rows=[dict(MP["rows"][0], id="s0101-1")]), dict(MP, rows=[dict(MP["rows"][0], type="")])):
        try:
            _pr.clean_month(_bad, ["A", "B"]); ck("month plan: refuses a bad file", False)
        except ValueError:
            pass
    ck("month plan: bad files are refused", True)
    # one clip per car: a sale row with three plates is split, the first car keeps the row's id
    import plan_month as _pm
    _b = {"id": _mid(_d1, 9), "date": _d1, "ch": _pm.CH_SALE, "type": "ขาย", "model": "Jazz", "plate": "1กก1, 2ขข2, 3คค3", "note": "เลือก: 1กก1 a · 2ขข2 b · 3คค3 c", "host": "แซน", "count": 3}
    _sp = _pm.split_cars([_b])
    ck("split cars: three rows, one plate each, first keeps the id, own note part", [x["id"] for x in _sp] == [_mid(_d1, 9), _mid(_d1, 309), _mid(_d1, 609)]
       and [x["plate"] for x in _sp] == ["1กก1", "2ขข2", "3คค3"] and _sp[1]["note"] == "เลือก: 2ขข2 b" and _sp[1]["of"] == _b["id"] and all(x["count"] is None for x in _sp))
    ck("split cars: joining gives the slot row back", _pm.join_cars(_sp) == [_b] and _pm.split_cars(_sp) == _sp)
    _SP = {"month": _m, "rows": [dict(x, ch="A") for x in _sp]}
    app.delete_doc("clips", _mid(_d1, 0)); _run(dict(MP, rows=[dict(_b, ch="A")]))
    r = _run(_SP)
    ck("split cars: the untouched 3-plate row becomes the first car and two clips are added", r[:2] == (2, 1) and app.get_doc("clips", _mid(_d1, 9))["plate"] == "1กก1"
       and "count" not in app.get_doc("clips", _mid(_d1, 9)) and app.get_doc("clips", _mid(_d1, 609))["plate"] == "3คค3" and _run(_SP)[:2] == (0, 0))
    for _i in (9, 309, 609):
        app.delete_doc("clips", _mid(_d1, _i))
    _run(dict(MP, rows=[dict(_b, ch="A")])); app.set_doc("clips", _mid(_d1, 9), {"hook": "ทีมใส่แล้ว"}, True)
    r = _run(_SP)
    ck("split cars: a 3-plate row the team works on stays whole, no clips added beside it", r[0] == 0 and app.get_doc("clips", _mid(_d1, 9))["plate"] == "1กก1, 2ขข2, 3คค3" and app.get_doc("clips", _mid(_d1, 309)) is None)
    app.delete_doc("clips", _mid(_d1, 9))
    for _i in (_mid(_d1, 0), _mid(_d1, 1)):
        app.delete_doc("clips", _i)
    app.delete_doc("lives", "ml" + _d1[5:7] + _d1[8:10])
bad = lambda **k: a.post("/api/plan/import", json=dict(PLAN, **k), headers=H).status_code
ck("plan import: refuses an unknown channel, a foreign row id, and oversized text", bad(channel="ไม่มีช่องนี้") == 400 and bad(rows=[dict(PLAN["rows"][0], id="row1")]) == 400
   and bad(rows=[dict(PLAN["rows"][0], plate="x" * 121)]) == 400 and bad(rows=[]) == 400 and a.get("/api/doc/clips/row1").get_json()["data"]["type"] == "ขาย")
ck("plan import: no key configured means a key is not accepted", anon.post("/api/plan/import", json=PLAN, headers=dict(H, **{"X-Oxlet-Plan-Key": "anything"})).status_code == 401)
app.PLAN_KEY = "test-plan-key-" + secrets.token_hex(8)
ck("plan import: wrong key refused, right key accepted without signing in", anon.post("/api/plan/import", json=PLAN, headers=dict(H, **{"X-Oxlet-Plan-Key": "wrong"})).status_code == 401
   and anon.post("/api/plan/import", json=PLAN, headers=dict(H, **{"X-Oxlet-Plan-Key": app.PLAN_KEY})).status_code == 200)
app.PLAN_KEY = ""
ck("the Hook/car panel flag is reported to the page", v.get("/api/me").get_json()["planScripts"] is True)
app.PLAN_SCRIPTS = False
ck("a server that cannot read cars gives formulas only, even when 'with cars' was chosen", v.get("/api/planscripts?day=" + _thu.isoformat()).get_json()["mode"] == "formula" and v.get("/api/me").get_json()["planScripts"] is False)
app.PLAN_SCRIPTS = True
a.put("/api/doc/config/planhelp", json={"mode": "off"}, headers=H)
ck("switched off again: the script API is closed", v.get("/api/planscripts").status_code == 404)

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

rep8, tot8 = lead.build_rows({1: {"guru": 3, "first": 2, "live_main": 4}}, prev, datetime.date(2026, 11, 1))
ck("lead table: 8th channel sits after the old columns and is in the totals",
   len(rep8[0]) == 34 and rep8[0][32] == "2" and rep8[0][2] == "3" and rep8[0][28] == "5" and rep8[0][30] == "9"
   and rep8[31][32] == "2" and lead.check(rep8, datetime.date(2026, 11, 1)) == "")

# licence-plate leads: counted from the database like the other channels (no longer the hand-typed number)
prev11 = {"set": [[""]] * 7, "rep": [["01/12/2026"] + ["9" if i == 11 else "" for i in range(1, 31)]]}
cmap = {"tiktokช่องบอสเจมส์ทะเบียนเทพ": "plate", "tiktokguru": "guru"}
cnt, um = lead.count_rows([("2026-12-01", "tiktokช่องบอสเจมส์ทะเบียนเทพ", True, 2), ("2026-12-01", "tiktokช่องบอสเจมส์ทะเบียนเทพ", False, 1),
                           ("2026-12-01", "เพจบอสเจมส์ทะเบียนเทพ", True, 5), ("2026-12-01", "tiktokguru", True, 4),
                           ("2026-12-01", "tiktokguru", False, 3), ("2026-12-02", "อื่นๆ", False, 6)], cmap)
ck("lead rows: plate tab counts only for the plate channel, other tabs as before", cnt == {1: {"plate": 3, "guru": 3}} and um == 6)
repP, totP = lead.build_rows(cnt, prev11, datetime.date(2026, 12, 2))
ck("lead table: plate column is the database count, not the stored 9", repP[0][11] == "3" and repP[0][28] == "6"
   and lead.check(repP, datetime.date(2026, 12, 2)) == "")

# a clip the team deleted must not come back when the plan file changes (feedback 16 ธ.ค. 69)
app.set_doc("clips", "m1299-1", {"ch": "A", "type": "ขาย"}); app.set_doc("clips", "m1299-2", {"ch": "A", "type": "ขาย"})
app.delete_doc("clips", "m1299-1")
_g = app.gone_clips()
app.set_doc("clips", "m1299-1", {"ch": "A", "type": "ขาย"})
ck("deleted clip: remembered as gone, a kept clip is not, and it is no longer gone once it exists again",
   "m1299-1" in _g and "m1299-2" not in _g and "m1299-1" not in app.gone_clips())
# home-screen icon: reachable without signing in
_ic = app.app.test_client()
_mf = _ic.get("/static/app.webmanifest")
ck("app icon: touch icon, favicon and every manifest icon load without a login",
   all(_ic.get(u).status_code == 200 and _ic.get(u).data[:4] == b"\x89PNG" for u in
       ["/static/icon-180.png", "/apple-touch-icon.png", "/favicon.ico"] + [i["src"] for i in _json.loads(_mf.data)["icons"]])
   and "apple-touch-icon" in app.login_page())
# สตอรี่รถ: the file in plans/ is valid; a broken one is refused
_sj = _json.loads((app.Path(__file__).resolve().parent.parent / "plans" / "stories.json").read_text(encoding="utf-8"))
def _srej(f):
    try:
        _pr.clean_stories(f)
    except ValueError:
        return True
    return False
_c0 = _sj["cars"][0]
ck("story cars: plans/stories.json is valid, duplicates / unknown rounds / odd photo names are refused",
   len(_pr.clean_stories(_sj)["cars"]) == len(_sj["cars"]) and _srej(dict(_sj, cars=[_c0, _c0]))
   and _srej(dict(_sj, cars=[dict(_c0, round="2020-01-01")])) and _srej(dict(_sj, cars=[dict(_c0, photo="http://evil/x.jpg")])))
# ลำดับถ่าย: the file in plans/ is valid; a broken one is refused
_sl = _json.loads((app.Path(__file__).resolve().parent.parent / "plans" / "shootlist.json").read_text(encoding="utf-8"))
def _slrej(f):
    try:
        _pr.clean_shootlist(f)
    except ValueError:
        return True
    return False
_q0 = _sl["cars"][0]
ck("shoot list: plans/shootlist.json is valid and unchanged by the import, duplicates / unknown rounds / odd ids are refused",
   _pr.clean_shootlist(_sl)["cars"] == _sl["cars"] and _slrej(dict(_sl, cars=[_q0, _q0]))
   and _slrej(dict(_sl, cars=[dict(_q0, round=99)])) and _slrej(dict(_sl, cars=[dict(_q0, id="x")])))
# รถรอถ่ายรูป: few photos = still waiting; plate-for-sale rows, sold cars and shot cars are left out
import photoq
_pq = photoq.rows_to_cars([
    ("C1", "1กก1", "(A) Honda HRV", "intake", "BK", 1, "2026-12-16", [{"thumb": "https://www.autosoftware.co.th/oxletauto/resource/cars/thumbs/a.jpeg"}]),
    ("C2", "2กก2", "(B) Almera", "show", "ON", 15, "2026-12-10", None),
    ("C3", "3กก3", "ทะเบียนเทพ 3กก3", "intake", "BK", 0, "2026-12-15", None),
    ("C4", "4กก4", "(C) City", "sold", "BK", 1, "2026-12-01", None),
    ("C5", "5กก5", "(D) Jazz", "repair", "ON", None, "2026-12-12", '[{"thumb": "http://evil/x.jpg"}]')])
ck("photo queue: cars with under 4 photos, newest first, only autosoft thumbs",
   [c["code"] for c in _pq] == ["C1", "C5"] and _pq[0]["thumb"].endswith("a.jpeg") and _pq[1]["thumb"] == "" and _pq[1]["n"] == 0)
_pf = photoq.clean_file({"cars": _pq, "at": 5})
_bad = lambda j: (lambda: photoq.clean_file(j))
def _raises(f):
    try:
        f(); return False
    except ValueError:
        return True
ck("photo queue file from the office PC: kept as is, a foreign picture link or a missing code is refused",
   _pf["cars"] == _pq and _pf["at"] == 5 and _pf["src"] == "pc" and _raises(_bad({"cars": [{"code": "X", "thumb": "http://evil/x"}]}))
   and _raises(_bad({"cars": [{"plate": "1"}]})) and _raises(_bad({"cars": "x"})))
_c3 = lambda: [{"code": k, "plate": "p" + k, "name": "(A) x", "stage": "intake", "branch": "BK", "n": 1, "in": "2026-12-1" + k, "thumb": ""} for k in "123"]
_sn = {"at": int(__import__("time").time() * 1000), "n": {"p1": 12}, "stock": ["p1", "p2", "p4"], "extra": [{"code": "4", "plate": "p4", "name": "(A) n", "stage": "intake", "branch": "", "n": 1, "in": "", "thumb": ""}]}
ck("photo queue: a fresh autosoft check drops cars with photos up or out of stock and adds cars the database lacks; an old one is ignored",
   [c["plate"] for c in photoq.apply_autosoft(_c3(), _sn)] == ["p2", "p4"] and [c["plate"] for c in photoq.apply_autosoft(_c3(), dict(_sn, at=1))] == ["p1", "p2", "p3"])
import datetime as _dt
_fr = photoq.rows_to_cars([("C9", "9กก9", "(A) Jazz", "intake", "BK", 1, _dt.date(2026, 12, 15), "https://www.autosoftware.co.th/oxletauto/resource/cars/thumbs/z.jpeg"),
                           ("C8", "8กก8", "(A) City", "intake", "ON", 0, "15/12/2569", None)])
ck("photo queue: rows from oxletcal_photo_queue() (thumb url, date or Thai date) read right",
   _fr[0]["thumb"].endswith("z.jpeg") and _fr[0]["in"] == "2026-12-15" and _fr[1]["in"] == "2026-12-15" and _fr[1]["thumb"] == "")
import tempfile as _tf
from pathlib import Path as _P
_pf2 = _P(_tf.mkdtemp()) / "photoq.json"
_pf2.write_text(_json.dumps({"cars": [], "autosoft": _sn}), encoding="utf-8")
_qs, photoq.query_server = photoq.query_server, lambda: _c3()
_got = {}
photoq.pull(lambda col, i, d: _got.update({col + "/" + i: d}), _pf2)
photoq.query_server = _qs
ck("photo queue server job: database list with the autosoft check from plans/photoq.json on top",
   [c["plate"] for c in _got["cache/photoq"]["cars"]] == ["p2", "p4"] and _got["cache/photoq"]["src"] == "db")
_store = {"config/photos": {"base": photoq.PHOTO_BASE, "photos": {"aa1": "a" * 32 + ".jpg"}, "at": ""}}
_gd = lambda c, i: _store.get(c + "/" + i)
def _sd(c, i, d): _store[c + "/" + i] = d
_t = lambda h: photoq.PHOTO_BASE + h * 32 + ".jpeg"
_n1 = photoq.add_photos([{"plate": "aa1", "thumb": _t("b")}, {"plate": "bb 2", "thumb": _t("c")}, {"plate": "cc3", "thumb": "https://evil.example/x.jpg"}], _gd, _sd)
_n2 = photoq.add_photos([{"plate": "bb2", "thumb": _t("d")}], _gd, _sd)
_ph = _store["config/photos"]["photos"]
ck("new-car photos: queue thumbs fill plates with no photo, update their own, never replace a file photo or take foreign urls",
   _n1 == 1 and _n2 == 1 and _ph["aa1"] == "a" * 32 + ".jpg" and _ph["bb2"] == "d" * 32 + ".jpeg" and "cc3" not in _ph
   and _store["config/photos"]["auto"] == ["bb2"])
_n3 = photoq.add_photos([{"plate": "aa1", "thumb": "", "branch": "ON"}, {"plate": "zz9", "thumb": "", "branch": "XX"}], _gd, _sd)
ck("branch: queue cars keep the branch of a plate fresh, unknown branch codes are ignored",
   _n3 == 1 and _store["config/photos"]["branch"] == {"aa1": "ON"} and _store["config/photos"]["photos"]["aa1"] == "a" * 32 + ".jpg")
ok = all(results)
print("\n%d checks, %s" % (len(results), "all passed" if ok else "%d FAILED" % results.count(False)))
raise SystemExit(0 if ok else 1)

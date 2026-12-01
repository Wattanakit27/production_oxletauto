# -*- coding: utf-8 -*-
"""Scripts and Hooks for the content plan, from the company database (read-only).

Reads the plan rows (dash_content_clip) of one Thursday-to-Wednesday round and the cars (cars_car), then lets
planscripts.build() write the Hook choices, per-car details, warnings and scripts. Nothing is written anywhere.

  python plan_week.py                 the round that contains today
  python plan_week.py 2026-11-26      the round that contains that day
  python plan_week.py next            the round after the current one

Never selected from the database: extra->detail and extra->owner (they hold the car owner's name).
"""
import datetime
import json
import re
import ssl
import sys
from pathlib import Path

import lead
import planscripts

HERE = Path(__file__).resolve().parent
BKK = datetime.timezone(datetime.timedelta(hours=7))


def round_of(day):
    """The Thursday-to-Wednesday round that contains `day`."""
    start = day - datetime.timedelta(days=(day.weekday() - 3) % 7)
    return start, start + datetime.timedelta(days=6)


def connect():
    import pg8000.native
    env = lead.read_env()
    if not env.get("PGPASSWORD"):
        raise RuntimeError("PGPASSWORD is empty in " + lead.ENV_FILE.name)
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    con = pg8000.native.Connection(user=env.get("PGUSER"), password=env["PGPASSWORD"], host=env.get("PGHOST"),
                                   port=int(env.get("PGPORT") or 5432), database=env.get("PGDATABASE"),
                                   ssl_context=ctx, timeout=30)
    con.run("SET default_transaction_read_only = on")
    con.run("SET statement_timeout = 30000")
    return con


def num(v):
    try:
        return int(float(v)) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def load(start, end, today=None):
    """Returns the `own` structure planscripts.build() expects, for the rows shot between start and end."""
    today = today or datetime.datetime.now(BKK).date()
    con = connect()
    try:
        rows = con.run(
            "select id, cast(shoot as text), cast(date as text), ch, type, model, left(coalesce(hook,''), 200), "
            "left(coalesce(story,''), 500), left(coalesce(cta,''), 200), host, status, coalesce(tt_video, '') "
            "from dash_content_clip where shoot between cast(:a as date) and cast(:b as date) order by shoot, id",
            a=start.isoformat(), b=end.isoformat())
        cars = con.run(
            "select plate, brand, model, year, color, km, stage, status, cast(cast(date_in as date) as text), "
            "extra->>'name', extra->>'price_num', extra->'price_was'->>'price', extra->'price_was'->>'at', "
            "cast(max(updated_at) over () as text) "
            "from cars_car where deleted_at is null and coalesce(plate, '') <> ''")
    finally:
        con.close()
    plan_rows = [{"id": r[0], "shoot": r[1] or "", "date": r[2] or "", "ch": r[3] or "", "type": r[4] or "", "model": r[5] or "",
                  "hook": r[6], "story": r[7], "cta": r[8], "host": r[9] or "", "status": r[10] or "", "ttVideo": r[11]} for r in rows]
    car_map = {}
    for c in cars:
        key = "".join((c[0] or "").split())
        if not key:
            continue
        car_map[key] = {"plate": key, "brand": c[1] or "", "model": c[2] or "", "year": c[3], "color": c[4] or "", "km": c[5],
                        "stage": c[6] or "", "status": c[7] or "", "dateIn": c[8] or "", "name": c[9] or "",
                        "price": num(c[10]), "was": num(c[11]), "wasAt": c[12] or ""}
    return {"planWeek": {"today": today.isoformat(), "start": start.isoformat(), "end": end.isoformat(), "rows": plan_rows},
            "cars": car_map, "carsAt": cars[0][13] if cars else ""}


_cars = {"at": 0.0, "map": {}, "carsAt": ""}
CARS_TTL = 600                                   # seconds: car data is re-read from the company database every 10 minutes


def load_cars(force=False):
    """All cars with a plate, keyed by the plate without spaces. Cached for a few minutes."""
    import time
    if not force and _cars["map"] and time.time() - _cars["at"] < CARS_TTL:
        return _cars["map"], _cars["carsAt"]
    import os
    fx = os.environ.get("OXLET_CARS_FIXTURE")        # tests only: a JSON file {"carsAt": "...", "cars": {plate: {...}}} instead of the database
    if fx:
        j = json.loads(Path(fx).read_text(encoding="utf8"))
        _cars.update(at=time.time(), map=j["cars"], carsAt=j.get("carsAt", ""))
        return _cars["map"], _cars["carsAt"]
    cars = None
    # On the real server the read-only account may not read cars_car itself: it calls the function oxletcal_cars(),
    # which returns only the columns below (see deploy/grant_cars.sh). Where that function does not exist (a
    # developer's computer with wider read access) the table is read directly, never extra->detail / extra->owner.
    con = connect()
    try:
        cars = con.run("select plate, brand, model, year, color, km, stage, status, cast(date_in as text), name, price_num, price_was, price_was_at, "
            "cast(max(updated_at) over () as text) from public.oxletcal_cars()")
    except Exception:
        cars = None
    finally:
        con.close()
    if cars is None:
        con = connect()
        try:
            cars = con.run(
                "select plate, brand, model, year, color, km, stage, status, cast(cast(date_in as date) as text), "
                "extra->>'name', extra->>'price_num', extra->'price_was'->>'price', extra->'price_was'->>'at', "
                "cast(max(updated_at) over () as text) "
                "from cars_car where deleted_at is null and coalesce(plate, '') <> ''")
        finally:
            con.close()
    car_map = {}
    for c in cars:
        key = "".join((c[0] or "").split())
        if key:
            car_map[key] = {"plate": key, "brand": c[1] or "", "model": c[2] or "", "year": c[3], "color": c[4] or "", "km": c[5],
                            "stage": c[6] or "", "status": c[7] or "", "dateIn": c[8] or "", "name": c[9] or "",
                            "price": num(c[10]), "was": num(c[11]), "wasAt": c[12] or ""}
    _cars.update(at=time.time(), map=car_map, carsAt=cars[0][13] if cars else "")
    return car_map, _cars["carsAt"]


def build_rows(rows, start, end, today=None, channel=None, use_cars=True):
    """Scripts for plan rows that are already in memory (our own web's clips). rows: dicts with id, shoot, ch, type,
    model, hook, story, cta, host, status. Cars still come from the company database (read-only)."""
    today = today or datetime.datetime.now(BKK).date()
    cars, cars_at = load_cars() if use_cars else ({}, "")       # formulas only: no database is touched
    own = {"planWeek": {"today": today.isoformat(), "start": start.isoformat(), "end": end.isoformat(),
                        "rows": sorted([r for r in rows if start.isoformat() <= (r.get("shoot") or "") <= end.isoformat()],
                                       key=lambda r: (r.get("shoot") or "", str(r.get("id"))))},
           "cars": cars, "carsAt": cars_at}
    return _build(own, channel)


def build(start, end, today=None, channel=None):
    return _build(load(start, end, today), channel)


def _build(own, channel=None):
    T = json.loads((HERE / "templates.json").read_text(encoding="utf8"))
    if channel:
        own["planWeek"]["rows"] = [r for r in own["planWeek"]["rows"] if r["ch"] == channel]
    # planscripts only treats a plan row's model as a real model when it knows the name (templates aliases or the
    # monthly model table, which this server does not have). Teach it the market models and any model name that
    # really appears in a car's name, so Hooks say "Civic FC" instead of a blank slot. No numbers are invented.
    names = [" ".join((c.get("name") or "").lower().split()) for c in own["cars"].values()]
    for r in own["planWeek"]["rows"]:
        m = (r.get("model") or "").strip()
        if m and m not in T["aliases"] and (m in T.get("marketModels", []) or any(m.lower() in n for n in names)):
            T["aliases"][m] = re.escape(m.lower())
    out = planscripts.build(own, stock={}, stock_prev={}, models={}, trend={}, T=T, channels=[], clips=[])
    # the row's own Hook / Story / CTA state, so a screen can show what is still empty
    by_id = {r["id"]: r for r in own["planWeek"]["rows"]}
    for it in out["items"]:
        r = by_id.get(it["planId"], {})
        it["hookEmpty"], it["ctaEmpty"] = not (r.get("hook") or "").strip(), not (r.get("cta") or "").strip()
    out["saleChannel"] = T.get("saleChannel", "")
    return out


def main(argv):
    today = datetime.datetime.now(BKK).date()
    arg = argv[1] if len(argv) > 1 else ""
    day = today + datetime.timedelta(days=7) if arg == "next" else (datetime.date.fromisoformat(arg) if arg else today)
    start, end = round_of(day)
    T = json.loads((HERE / "templates.json").read_text(encoding="utf8"))
    out = build(start, end, today, T.get("saleChannel"))
    print("รอบ %s ถึง %s · %s · %d แถว · รถในฐานข้อมูล %d คัน (ข้อมูลรถ ณ %s)" % (start, end, T.get("saleChannel"), len(out["items"]), out["carCount"], out["carsAt"][:16]))
    if not out["items"]:
        print("ยังไม่มีแผนของรอบนี้ในตาราง")
    for it in out["items"]:
        print("\n[%s] #%s %s · %s · สูตร: %s%s" % (it["shoot"], it["planId"], it["name"], it["who"] or "-", it["formula"], "" if it["proofLevel"] == "own" else " (ทดลอง)"))
        print("   Hook ในตาราง: %s | CTA ในตาราง: %s" % ("ว่าง" if it["hookEmpty"] else "มีแล้ว", "ว่าง" if it["ctaEmpty"] else "มีแล้ว"))
        for i, h in enumerate(it["hooks"], 1):
            print("   Hook %d: %s" % (i, h["say"]))
        for c in it["cars"]:
            print("   รถ %s · %s · เกรด %s · %s บาท · %s กม. · %s · เข้ามา %s วัน · %s%s%s" % (
                c["plate"], c["name"], c["grade"] or "-", "{:,}".format(c["price"]) if c["price"] else "-", "{:,}".format(c["km"]) if c["km"] else "-",
                c["color"] or "-", c["days"] if c["days"] is not None else "-", c["stage"], (" · ⚠ " + " / ".join(c["warn"])) if c["warn"] else "", (" · " + c["swap"]) if c["swap"] else ""))
        for n in it["notes"]:
            print("   หมายเหตุ: " + n)


if __name__ == "__main__":
    main(sys.argv)

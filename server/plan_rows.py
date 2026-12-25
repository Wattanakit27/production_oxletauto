# -*- coding: utf-8 -*-
"""Putting planned sale-channel rows on the calendar, the same way wherever it happens: on the computer that
made the plan (plan_pick.py write) or on the real web when the plan is sent to it (/api/plan/import).

A row placed by the planner is refreshed later only while nobody has touched it: Story, model and topic are still
what the planner wrote (plates included), the Hook is empty, it is not shot, it is still waiting to shoot and its day has not passed.
Anything the team changed is left alone. Hook and CTA are never written here.
The note is replaced only while it is still the planner's own note: a note the team typed stays.
"""
import re
import time

ID_RE = re.compile(r"^s\d{4}-\d{1,2}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
LIMITS = {"type": 40, "model": 60, "plate": 120, "story": 500, "note": 600}
MAX_ROWS = 60
# rows placed before the planner remembered its own note: these are the ways its notes begin
PLANNER_NOTES = ("เลือกจากชีท Monitor: ", "รุ่นทำตลาดที่พร้อมขายเหลือน้อยที่สุด: ", "ขายภาพรวมของรุ่น ไม่ล็อกทะเบียน: ")


def clean(payload, channels):
    """Checks a plan sent from outside. Returns (channel, rows) or raises ValueError with a short reason."""
    if not isinstance(payload, dict) or not isinstance(payload.get("rows"), list):
        raise ValueError("not a plan file")
    channel = str(payload.get("channel") or "")
    if channel not in channels:
        raise ValueError("unknown channel")
    if not payload["rows"] or len(payload["rows"]) > MAX_ROWS:
        raise ValueError("no rows, or too many rows")
    rows, seen = [], set()
    for r in payload["rows"]:
        if not isinstance(r, dict):
            raise ValueError("bad row")
        rid, date = str(r.get("id") or ""), str(r.get("date") or "")
        if not ID_RE.match(rid) or not DATE_RE.match(date) or rid in seen or rid[1:5] != date[5:7] + date[8:10]:
            raise ValueError("bad row id or date")
        seen.add(rid)
        row = {"id": rid, "date": date}
        for k, n in LIMITS.items():
            v = r.get(k) or ""
            if not isinstance(v, str) or len(v) > n:
                raise ValueError("bad " + k)
            row[k] = v
        if not row["type"] or not row["model"]:
            raise ValueError("a row needs a topic and a model")
        c = r.get("count")
        row["count"] = c if isinstance(c, int) and 1 <= c <= 9 else None
        rows.append(row)
    return channel, rows


def apply(rows, channel, have, set_doc, today, by="u_local"):
    """have: {doc id: clip data} of the clips now. Returns (added, refreshed, left alone)."""
    now, added, refreshed, kept = int(time.time() * 1000), 0, 0, 0
    for r in rows:
        auto = {"plate": r["plate"], "story": r["story"], "model": r["model"], "type": r["type"], "note": r["note"]}
        cur = have.get(r["id"])
        if cur is None:
            doc = {"date": r["date"], "shoot": "", "ch": channel, "type": r["type"], "model": r["model"], "plate": r["plate"], "hook": "", "story": r["story"],
                   "cta": "", "host": "", "owner": "", "note": r["note"], "status": "รอถ่าย", "shot": False, "cam": "", "posts": {}, "auto": auto,
                   "createdAt": now, "updatedAt": now, "updatedBy": by}
            if r.get("count"):
                doc["count"] = r["count"]
            set_doc("clips", r["id"], doc)
            added += 1
            continue
        a = cur.get("auto") or {"plate": cur.get("plate"), "story": cur.get("story"), "model": cur.get("model"), "type": cur.get("type")}
        untouched = ((cur.get("story") or "") == (a.get("story") or "") and (cur.get("plate") or "") == (a.get("plate") or "")
                     and cur.get("model") == a.get("model") and cur.get("type") == a.get("type")
                     and cur.get("ch") == channel and not (cur.get("hook") or "").strip() and not cur.get("shot")
                     and (cur.get("status") or "") in ("", "รอถ่าย") and (cur.get("date") or "") >= today)
        if not untouched:
            kept += 1
        elif (cur.get("plate") or "", cur.get("story") or "", cur.get("model"), cur.get("type")) != (r["plate"], r["story"], r["model"], r["type"]):
            note = cur.get("note") or ""
            ours = note == a["note"] if isinstance(a.get("note"), str) else note.startswith(PLANNER_NOTES)
            new = {"type": r["type"], "model": r["model"], "plate": r["plate"], "story": r["story"], "auto": auto, "updatedAt": now, "updatedBy": by}
            if ours or not note.strip():
                new["note"] = r["note"]
            set_doc("clips", r["id"], new, True)
            refreshed += 1
    return added, refreshed, kept


# ---- the month plan: every channel in one file (plans/month-YYYY-MM.json), dates are SHOOT dates
MONTH_ID_RE = re.compile(r"^m\d{4}-\d{1,3}$")
PHOTO_NAME_RE = re.compile(r"^[0-9a-f]{32}\.(jpe?g|png|webp)$", re.I)
MONTH_RE = re.compile(r"^\d{4}-\d{2}$")
MONTH_LIMITS = {"type": 40, "model": 60, "plate": 120, "note": 600, "host": 40, "hook": 400, "story": 2000, "cta": 600}
MONTH_MAX_ROWS = 400


def _mine(cur):
    """True while a planned row is still exactly what the planner wrote and nobody has started on it (any date)."""
    a = cur.get("auto")
    if not isinstance(a, dict):
        return False
    return ((cur.get("story") or "") == (a.get("story") or "") and (cur.get("plate") or "") == (a.get("plate") or "")
            and (cur.get("model") or "") == (a.get("model") or "") and cur.get("type") == a.get("type")
            and (cur.get("hook") or "").strip() == (a.get("hook") or "").strip() and not cur.get("shot") and (cur.get("status") or "") in ("", "รอถ่าย"))


def clean_month(payload, channels):
    """Checks a month plan. Returns (month, rows, lives) or raises ValueError with a short reason."""
    if not isinstance(payload, dict) or not isinstance(payload.get("rows"), list) or not MONTH_RE.match(str(payload.get("month") or "")):
        raise ValueError("not a month plan file")
    month = payload["month"]
    if not payload["rows"] or len(payload["rows"]) > MONTH_MAX_ROWS:
        raise ValueError("no rows, or too many rows")
    rows, seen = [], set()
    for r in payload["rows"]:
        if not isinstance(r, dict):
            raise ValueError("bad row")
        rid, shoot, post, ch = str(r.get("id") or ""), str(r.get("shoot") or ""), str(r.get("date") or ""), str(r.get("ch") or "")
        day = shoot or post                                 # a row is planned by its shoot day or by its post day, never both
        if (shoot and post) or not MONTH_ID_RE.match(rid) or not DATE_RE.match(day) or rid in seen or day[:7] != month or rid[1:5] != day[5:7] + day[8:10]:
            raise ValueError("bad row id or date")
        if ch not in channels:
            raise ValueError("unknown channel")
        seen.add(rid)
        row = {"id": rid, "shoot": shoot, "date": post, "ch": ch}
        for k, n in MONTH_LIMITS.items():
            v = r.get(k) or ""
            if not isinstance(v, str) or len(v) > n:
                raise ValueError("bad " + k)
            row[k] = v
        if not row["type"]:
            raise ValueError("a row needs a topic")
        c = r.get("count")
        row["count"] = c if isinstance(c, int) and 1 <= c <= 9 else None
        of = r.get("of")                                    # a car split out of a sale row names the row it came from
        if of is not None and (not isinstance(of, str) or not MONTH_ID_RE.match(of) or of == rid):
            raise ValueError("bad row link")
        row["of"] = of or ""
        rows.append(row)
    lives = []
    for l in payload.get("lives") or []:
        if (not isinstance(l, dict) or not DATE_RE.match(str(l.get("date") or "")) or l.get("ch") not in channels or str(l["date"])[:7] != month
                or any(not isinstance(l.get(k) or "", str) or len(l.get(k) or "") > 300 for k in ("model", "note")) or len(lives) >= 40):
            raise ValueError("bad live row")
        lives.append({"id": "ml" + l["date"][5:7] + l["date"][8:10], "date": l["date"], "ch": l["ch"], "model": l.get("model") or "", "note": l.get("note") or ""})
    return month, rows, lives


def apply_month(month, rows, lives, have, have_lives, set_doc, delete_doc, today, by="u_planner"):
    """Puts a month plan on the calendar. New rows are added; a row nobody touched and whose day has not passed
    follows the plan (channel and dates too); anything else is left alone. Planner rows that are no longer in the plan (rows of this month from
    an earlier month plan, and the sale-round rows this replaces) are removed, but only while nobody has touched them.
    Returns (added, refreshed, left alone, removed, lives added)."""
    now, added, refreshed, kept, removed = int(time.time() * 1000), 0, 0, 0, 0
    ids = {r["id"] for r in rows}
    for r in rows:
        # hook / story / cta written by the planner count as the planner's own: the row stays "untouched" until the team edits them
        auto = {"plate": r["plate"], "story": r["story"], "hook": r["hook"], "cta": r["cta"], "model": r["model"], "type": r["type"], "note": r["note"]}
        cur = have.get(r["id"])
        if cur is None and r.get("of"):
            # a car split out of a sale row: when the team already works on that row with all its plates in it
            # (or its day has passed), the row stays as it is and no extra clip is added beside it
            b = have.get(r["of"])
            if b is not None and "," in (b.get("plate") or "") and not (_mine(b) and (b.get("shoot") or b.get("date") or "") >= today):
                kept += 1
                continue
        mine = cur is not None and _mine(cur) and (cur.get("shoot") or cur.get("date") or "") >= today
        same = cur is not None and (cur.get("ch"), cur.get("date") or "", cur.get("shoot") or "", cur.get("plate") or "", cur.get("model") or "", cur.get("type"),
                                    cur.get("hook") or "", cur.get("story") or "", (cur.get("auto") or {}).get("cta") or "") == (
            r["ch"], r["date"], r["shoot"], r["plate"], r["model"], r["type"], r["hook"], r["story"], r["cta"])
        if cur is None or (mine and not same):
            doc = {"date": r["date"], "shoot": r["shoot"], "ch": r["ch"], "type": r["type"], "model": r["model"], "plate": r["plate"], "hook": r["hook"], "story": r["story"], "cta": r["cta"],
                   "host": r["host"], "owner": "", "note": r["note"], "status": "รอถ่าย", "shot": False, "cam": "", "posts": {}, "auto": auto,
                   "createdAt": now, "updatedAt": now, "updatedBy": by}
            if r["count"]:
                doc["count"] = r["count"]
            if cur is not None:                               # the planner's own row: it becomes what the plan says now
                note = cur.get("note") or ""
                if note.strip() and note != (cur["auto"].get("note") or ""):
                    doc["note"] = note                      # a note the team typed stays
                own_cta = (cur.get("cta") or "") not in ("", cur["auto"].get("cta") or "")   # a CTA the team typed stays
                doc.update(host=cur.get("host") or r["host"], owner=cur.get("owner") or "", cta=cur.get("cta") if own_cta else r["cta"], createdAt=cur.get("createdAt") or now)
                if cur.get("review"):                       # the team's review mark (ขอข้อมูลเพิ่ม / ผ่าน) stays
                    doc["review"] = cur["review"]
            set_doc("clips", r["id"], doc)
            added, refreshed = added + (cur is None), refreshed + (cur is not None)
        elif not mine:
            kept += 1
    mm = month[5:7]
    for cid, cur in have.items():
        old_round, old_month = bool(re.match(r"^s%s\d\d-\d{1,2}$" % mm, cid)), bool(MONTH_ID_RE.match(cid)) and cid[1:3] == mm and cid not in ids
        if (old_round or old_month) and _mine(cur) and (old_round or (cur.get("shoot") or cur.get("date") or "") >= today):
            delete_doc("clips", cid)
            removed += 1
    live_added = 0
    for l in lives:
        if l["id"] not in have_lives and not any(x.get("date") == l["date"] and x.get("ch") == l["ch"] for x in have_lives.values()):
            set_doc("lives", l["id"], {"date": l["date"], "time": "", "ch": l["ch"], "host": "", "model": l["model"], "plate": "", "note": l["note"],
                                       "createdAt": now, "updatedAt": now, "updatedBy": by})
            live_added += 1
    return added, refreshed, kept, removed, live_added


def clean_shootlist(j):
    """plans/shootlist.json: the cars to film, in order, grouped in rounds (tab ลำดับถ่าย)."""
    if not isinstance(j, dict) or not isinstance(j.get("cars"), list) or not 1 <= len(j["cars"]) <= 200 or not isinstance(j.get("rounds"), list):
        raise ValueError("bad shoot list")
    rounds = [{"n": int(r["n"]), "name": str(r.get("name") or "")[:80]} for r in j["rounds"]]
    cars, seen = [], set()
    for c in j["cars"]:
        cid = str(c.get("id") or "") if isinstance(c, dict) else ""
        if not re.match(r"^q\d{8}-\d{1,3}$", cid) or cid in seen or c.get("round") not in {r["n"] for r in rounds} or not c.get("model") or not isinstance(c.get("points"), list):
            raise ValueError("bad shoot car " + cid)
        seen.add(cid)
        cars.append(dict({k: str(c.get(k) or "")[:300] for k in ("plate", "model", "km", "tag", "hook", "shot", "check", "dont", "reply")},
                         id=cid, n=int(c["n"]), round=c["round"], price=int(c.get("price") or 0), points=[str(p)[:300] for p in c["points"]][:12]))
    return {"title": str(j.get("title") or "")[:80], "rounds": rounds, "cars": cars, "at": str(j.get("at") or "")[:10]}


def clean_stories(j):
    """plans/stories.json: the cars whose story the buyers told in the Thursday meeting. No owner stories in it:
    the repository is public, so the page links to the Drive file instead."""
    if not isinstance(j, dict) or not isinstance(j.get("cars"), list) or not 1 <= len(j["cars"]) <= 1000 or not isinstance(j.get("rounds"), list):
        raise ValueError("bad stories file")
    rounds = [{"date": str(r["date"]), "file": str(r.get("file") or "")} for r in j["rounds"] if isinstance(r, dict) and DATE_RE.match(str(r.get("date") or ""))]
    dates, cars, seen = {r["date"] for r in rounds}, [], set()
    for c in j["cars"]:
        cid = str(c.get("id") or "") if isinstance(c, dict) else ""
        photo = str(c.get("photo") or "") if cid else ""
        if not re.match(r"^\d{8}-\d{1,3}$", cid) or cid in seen or c.get("round") not in dates or not c.get("model") or (photo and not PHOTO_NAME_RE.match(photo)):
            raise ValueError("bad story car " + cid)
        seen.add(cid)
        cars.append({"id": cid, "round": c["round"], "model": str(c["model"])[:80], "plate": str(c.get("plate") or "")[:20], "photo": photo,
                     "guess": bool(c.get("guess")), "hide": bool(c.get("hide"))})
    return {"rounds": rounds, "cars": cars, "at": str(j.get("at") or "")[:10]}

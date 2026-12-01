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

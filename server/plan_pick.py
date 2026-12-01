# -*- coding: utf-8 -*-
"""Trial: lay out one Thursday-to-Wednesday round for the sale channel from the Monitor stock sheet.

  python plan_pick.py data/monitor/stock-YYYYMMDD.json 2026-12-03          show the proposal only
  python plan_pick.py data/monitor/stock-YYYYMMDD.json 2026-12-03 write    also put the rows on our calendar
  ... publish                also commit plans/plan-<round start>.json and push it; the real web imports it by itself
  ... export                 also save data/monitor/plan-<round start>.json, a file an admin can upload on the real web
  ... push=https://host      also send the rows to that server (needs data/plan-push.key = the server's OXLET_PLAN_KEY)

What goes on which day comes from the weekly topics of the sale channel (config/weekly, e.g. "ขาย + ไฟแนนซ์").
Team rules used (from the 23 Nov planning notes):
  - only the 14 market models; a "ขาย" row = one model, 3 cars, 3 plates; plates go in the plate field, Story and Hook stay empty
  - cars must be "พร้อมขาย"; order: red-flag cars first (price above what the same model really sold for), then the
    longest in stock; plates not yet in any earlier plan first, a plate used before is marked "(เคยถ่าย)"
  - "รับซื้อ" = the market model with the fewest ready cars; "ไฟแนนซ์" = market models not used for "ขาย" this round,
    most ready cars first; no model twice in one round
Not known from this sheet: the car grade (grade D cars cannot be removed here) and the other channels' plans.
"""
import datetime
import json
import os
import re
import sqlite3
import sys
import time
from pathlib import Path

import app
import monitor_sheet
import plan_week

HERE = Path(__file__).resolve().parent
READY = "พร้อมขาย"
TH_DOW = ["จ.", "อ.", "พ.", "พฤ.", "ศ.", "ส.", "อา."]


def used_plates(T, stock_plates, before):
    """Plates that were already in a plan dated before the round being planned: today's clips plus every database
    backup (the cleared months). Rows of the round itself and of later rounds are not counted, so planning a round
    again gives the same answer and an earlier round is never reshuffled by a later one."""
    rx = re.compile(T["words"]["plateRegex"])
    text = lambda j: " ".join(str(j.get(k) or "") for k in ("story", "hook", "plate"))
    early = lambda j: (j.get("date") or j.get("shoot") or "") < before
    texts = [text(d["data"]) for d in app.list_col("clips")[0] if early(d["data"])]
    for f in sorted((app.DATA / "backups").glob("*.sqlite")):
        try:
            con = sqlite3.connect(f)
            for (body,) in con.execute("select body from docs where col = 'clips'"):
                j = json.loads(body)
                if early(j):
                    texts.append(text(j))
            con.close()
        except sqlite3.Error:
            pass
    used = set()
    for t in texts:
        for m in rx.finditer(t):
            p = re.sub(r"\s+", "", m.group(1))
            if p in stock_plates:
                used.add(p)
    return used


def propose(monitor_file, day):
    T = json.loads((HERE / "templates.json").read_text(encoding="utf8"))
    sale_ch, market = T["saleChannel"], T["marketModels"]
    title, cars = monitor_sheet.load(monitor_file)
    start, end = plan_week.round_of(day)
    used = used_plates(T, {c["plate"] for c in cars}, start.isoformat())
    weekly = ((app.get_doc("config", "weekly") or {}).get("topics") or {}).get(sale_ch) or {}
    slots = []                                              # (date, type) in day order
    for n in range(7):
        d = start + datetime.timedelta(days=n)
        topic = str(weekly.get(str((d.weekday() + 1) % 7)) or "")          # config uses 0 = Sunday
        for typ in [x.strip() for x in re.split(r"[+,/]", topic) if x.strip()]:
            slots.append((d, typ))
    by_model = {m: [c for c in cars if c["model"] == m] for m in market}
    ready = {m: sorted([c for c in v if c["status"] == READY], key=lambda c: (c["plate"] in used, not c["red"], -(c["age"] or 0))) for m, v in by_model.items()}
    fresh = lambda m: [c for c in ready[m] if c["plate"] not in used]
    # sale models: at least 3 ready cars; most unshot red-flag cars first, then most unshot cars, then oldest
    rank = sorted([m for m in market if len(ready[m]) >= 3],
                  key=lambda m: (-min(3, sum(1 for c in fresh(m) if c["red"])), -min(3, len(fresh(m))), -sum((c["age"] or 0) for c in ready[m][:3])))
    n_sale = sum(1 for _, t in slots if t == "ขาย")
    sale_models = rank[:n_sale]
    left = [m for m in market if m not in sale_models]
    buy_models = sorted(left, key=lambda m: (len(ready[m]), len(by_model[m])))
    fin_models = sorted(left, key=lambda m: (-len(ready[m]), m))
    rows, si, bi, fi, taken = [], 0, 0, 0, set()
    for d, typ in slots:
        row = {"date": d.isoformat(), "type": typ, "model": "", "plate": "", "story": "", "marks": "", "note": "", "count": None, "cars": []}
        if typ == "ขาย":
            if si >= len(sale_models):
                row["note"] = "ไม่มีรุ่นทำตลาดที่พร้อมขายครบ 3 คันเหลือแล้ว ให้ทีมเลือกรุ่นเอง"
            else:
                m = sale_models[si]; si += 1; taken.add(m)
                pick = ready[m][:3]
                # plates go in the row's plate field; Story stays empty for the team; the marks are in the note
                row.update(model=m, count=3, cars=pick, plate=", ".join(c["plate"] for c in pick),
                           marks=" / ".join(("🔴 " if c["red"] else "") + c["plate"] + (" (เคยถ่าย)" if c["plate"] in used else "") for c in pick),
                           note="เลือกจากชีท Monitor: " + " · ".join("%s ค้าง %s วัน ราคา %s%s%s" % (
                               c["plate"], c["age"] if c["age"] is not None else "?", "{:,}".format(c["price"]) if c["price"] else "?",
                               " 🔴 ธงแดง" if c["red"] else "", " (เคยถ่าย)" if c["plate"] in used else "") for c in pick))
        elif typ == "รับซื้อ":
            m = next((x for x in buy_models[bi:] if x not in taken), "")
            if m:
                bi = buy_models.index(m) + 1; taken.add(m)
                row.update(model=m, note="รุ่นทำตลาดที่พร้อมขายเหลือน้อยที่สุด: พร้อมขาย %d คัน จากทั้งหมด %d คันในสต็อก" % (len(ready[m]), len(by_model[m])))
        elif typ == "ไฟแนนซ์":
            m = next((x for x in fin_models[fi:] if x not in taken), "")
            if m:
                fi = fin_models.index(m) + 1; taken.add(m)
                row.update(model=m, note="ขายภาพรวมของรุ่น ไม่ล็อกทะเบียน: พร้อมขาย %d คัน%s" % (len(ready[m]), " (ถ่ายครบทุกคันแล้ว)" if ready[m] and not fresh(m) else ""))
        rows.append(row)
    return {"title": title, "start": start, "end": end, "channel": sale_ch, "rows": rows, "usedCount": len(used), "cars": len(cars),
            "skipped": [(m, len(ready[m])) for m in market if len(ready[m]) < 3]}


def plan_payload(p):
    """The proposal as the small file / request the real web accepts (rows with a model only)."""
    return {"channel": p["channel"], "start": p["start"].isoformat(), "end": p["end"].isoformat(), "source": p["title"][:120],
            "rows": [{"id": "s%s-%d" % (r["date"][5:].replace("-", ""), i), "date": r["date"], "type": r["type"], "model": r["model"],
                      "plate": r["plate"], "story": r["story"], "note": r["note"], "count": r["count"]} for i, r in enumerate(p["rows"]) if r["model"]]}


def write(p):
    """Puts the proposed rows on this computer's calendar (see plan_rows.apply for what is and is not touched)."""
    import plan_rows
    have = {d["id"]: d["data"] for d in app.list_col("clips")[0]}
    return plan_rows.apply(plan_payload(p)["rows"], p["channel"], have, app.set_doc, datetime.datetime.now(plan_week.BKK).date().isoformat())


def push(p, url):
    """Sends the rows to another server (the real web). The key is read from data/plan-push.key and never printed."""
    import urllib.error
    import urllib.request
    key_file = app.DATA / "plan-push.key"
    if not key_file.exists():
        return "ยังไม่มีไฟล์กุญแจ %s จึงยังส่งขึ้นเว็บจริงไม่ได้ (ใช้วิธีอัปโหลดไฟล์แผนในหน้าตั้งค่าแทนได้)" % key_file
    req = urllib.request.Request(url.rstrip("/") + "/api/plan/import", data=json.dumps(plan_payload(p), ensure_ascii=False).encode("utf8"), method="POST",
                                 headers={"Content-Type": "application/json", "X-Oxlet": "1", "X-Oxlet-Plan-Key": key_file.read_text(encoding="utf8").strip()})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            j = json.loads(r.read().decode("utf8"))
        return "ส่งขึ้น %s แล้ว: เพิ่ม %d แถว · อัปเดต %d แถว · ไม่แตะ %d แถว" % (url, j.get("added", 0), j.get("refreshed", 0), j.get("kept", 0))
    except urllib.error.HTTPError as e:
        return "ส่งขึ้น %s ไม่สำเร็จ (HTTP %d)" % (url, e.code)
    except (urllib.error.URLError, OSError) as e:
        return "ส่งขึ้น %s ไม่สำเร็จ: %s" % (url, type(e).__name__)


def publish(p):
    """Saves the plan as plans/plan-<round start>.json in the repository this folder belongs to, commits only that
    file and pushes it. The real web pulls the repository every minute and imports changed plan files."""
    import subprocess
    # a clean copy of the repository kept only for this (OXLET_PUBLISH_REPO in data/settings.env), else this folder's own
    repo = Path(os.environ.get("OXLET_PUBLISH_REPO") or HERE.parent)
    if not (repo / ".git").exists():
        return "ไม่พบ git repo ที่ %s จึงส่งขึ้น GitHub ไม่ได้" % repo
    rel = "plans/plan-%s.json" % p["start"].isoformat()
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    git = lambda *a: subprocess.run(["git", "-C", str(repo)] + list(a), capture_output=True, text=True, encoding="utf8", errors="replace", env=env, timeout=120)
    git("pull", "-q", "--ff-only", "origin", "main")       # pick up code pushed from elsewhere first; harmless if it cannot
    (repo / "plans").mkdir(exist_ok=True)
    (repo / rel).write_text(json.dumps(plan_payload(p), ensure_ascii=False, indent=1) + "\n", encoding="utf8", newline="\n")
    git("add", "--", rel)
    if git("diff", "--cached", "--quiet", "--", rel).returncode == 0:
        return "แผนรอบ %s เหมือนที่อยู่บน GitHub แล้ว ไม่ต้องส่ง" % p["start"]
    c = git("commit", "-q", "-m", "แผนรอบช่องขาย %s ถึง %s (จากชีท Monitor)" % (p["start"], p["end"]), "--", rel)
    if c.returncode != 0:
        return "commit ไม่สำเร็จ: " + (c.stderr or c.stdout).strip()[:200]
    r = git("push", "origin", "HEAD:main")
    if r.returncode != 0:
        return "push ไม่สำเร็จ (แผนยังไม่ขึ้นเว็บจริง): " + (r.stderr or r.stdout).strip()[-300:]
    return "ส่งแผนรอบ %s ขึ้น GitHub แล้ว เว็บจริงจะนำเข้าเองภายใน 1 ถึง 2 นาที" % p["start"]


def main(argv):
    if len(argv) < 3:
        print(__doc__); return
    today = datetime.datetime.now(plan_week.BKK).date()
    # "next" = the round that starts on the coming Thursday (on a Monday: the Thursday three days later)
    day = today + datetime.timedelta(days=(3 - today.weekday()) % 7 or 7) if argv[2] == "next" else datetime.date.fromisoformat(argv[2])
    p = propose(argv[1], day)
    print(p["title"])
    print("รอบ %s ถึง %s · %s · รถในชีท %d คัน · ทะเบียนที่เคยอยู่ในแผนแล้ว %d คัน" % (p["start"], p["end"], p["channel"], p["cars"], p["usedCount"]))
    for r in p["rows"]:
        d = datetime.date.fromisoformat(r["date"])
        print("%s %s | %-8s | %-14s | %s" % (TH_DOW[d.weekday()], d.strftime("%d/%m"), r["type"], r["model"] or "-", r["marks"] or r["note"]))
        for c in r["cars"]:
            print("        %-9s %s · ค้าง %s วัน · %s บาท%s%s" % (c["plate"], c["status"], c["age"], "{:,}".format(c["price"]) if c["price"] else "?", " · 🔴 " + c["advice"][2:60].strip() if c["red"] else "", " · เคยถ่าย" if c["plate"] + " (เคยถ่าย)" in r["marks"] else ""))
    if p["skipped"]:
        print("รุ่นทำตลาดที่พร้อมขายไม่ถึง 3 คัน (ไม่ลงคลิปขาย): " + ", ".join("%s %d คัน" % x for x in p["skipped"]))
    opts = argv[3:]
    if "write" in opts:
        print("ลงปฏิทิน: เพิ่ม %d แถว · อัปเดต %d แถว · ไม่แตะ %d แถว (ทีมแก้แล้ว ถ่ายแล้ว หรือเลยวันแล้ว)" % write(p))
    if "export" in opts:                                 # a file an admin can upload on the real web's settings page
        out = app.DATA / "monitor" / ("plan-%s.json" % p["start"].isoformat())
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(plan_payload(p), ensure_ascii=False, indent=1), encoding="utf8")
        print("ไฟล์แผนสำหรับอัปโหลด: %s" % out)
    if "publish" in opts:                                # send it to the real web through the repository
        print(publish(p))
    for o in opts:
        if o.startswith("push="):
            print(push(p, o[5:]))


if __name__ == "__main__":
    main(sys.argv)

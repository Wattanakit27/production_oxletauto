# -*- coding: utf-8 -*-
"""Monthly content plan for every channel, following the team's guide in Drive
("02_คู่มือวางคอนเท้นรายเดือน_สำหรับAI.md", folder "Monitor → วางคอนเท้น").  Draft only: prints / saves a table, writes nothing
to any calendar.

  python plan_month.py <stock copy .json> <shot plates .json> 2026-12 [holiday,holiday] [out folder] [price-cut list .json]
  python plan_month.py update <fresh stock .json> [write] [publish]
      the weekly update (guide step 6): reads this month's plan from the repository (plans/month-YYYY-MM.json), keeps
      every day up to and including today exactly as it is, plans the later days again from the fresh stock sheet and
      from what the portal says was shot; "write" puts it on this computer's calendar, "publish" commits and pushes
      that one file so the real web imports it. On the calendar only rows nobody touched are changed.

Inputs that change every month are at the top (LEADS = section 1 of 01_สรุปตัวเลขสิ้นเดือน.md of the month that just ended).
A channel that has daily topics on the web (settings > หัวข้อประจำวัน: sale, main, Guru, plates) is planned by POST date:
one row per topic of the day, every day of the month, Sundays and holidays too (the user's decision, 1 Dec 2026).
San posts every day, 2 clips a day (the user's decision, 1 Dec 2026), so it is planned by POST date too (POST_PER_DAY).
The 888 channel is planned by SHOOT date, Monday-Saturday without holidays, as the guide says.
Weeks run Monday-Sunday, week 1 starts on the 1st.
"""
import calendar
import collections
import datetime
import json
import os
import sys
from pathlib import Path

import monitor_sheet

HERE = Path(__file__).resolve().parent
READY, REPAIR = "พร้อมขาย", "อยู่ระหว่างการซ่อม"
DOW = ["จ.", "อ.", "พ.", "พฤ.", "ศ.", "ส.", "อา."]
CH_SALE, CH_MAIN, CH_GURU, CH_SAN, CH_888, CH_PLATE = "ช่องขายบอส", "ช่องหลัก", "ช่อง Guru", "ช่องแซน", "ช่องไลฟ์ 888", "ช่องบอสเจมส์ทะเบียน"

# month-end numbers (Nov 2026): model in the stock sheet -> (lead target, real leads, need to buy)
LEADS = {"Fortuner": (200, 99, 3), "MuX": (200, 37, 6), "Everest": (100, 38, 3), "Pajero": (100, 44, 2), "Civic FC": (250, 138, 3),
         "Civic FE": (350, 134, 7), "City 4 ประตู": (250, 53, 7), "City 5 ประตู": (300, 42, 6), "HRV": (400, 129, 16), "CRV": (150, 42, 4),
         "Mazda2": (250, 36, 8), "Mazda3": (300, 177, 4), "Yaris Ativ": (400, 161, 8), "Corolla Cross": (100, 37, 2)}
NO_EXTRA = {"Pajero"}                       # leads are there, sales cannot close: no extra content (guide 4.1)
BOOKED_NOT_OUT = ["Mazda2"]                 # booked but not released: finance clips help
PER_WEEK = {CH_MAIN: 6, CH_GURU: 4, CH_SAN: 14, CH_888: 10, CH_PLATE: 6}
POST_PER_DAY = {CH_SAN: 2}                  # channels without daily topics that still post every day: clips per day
MAIN_TOPICS = ["คุยกับลูกค้า", "Real", "VS", "ไฟแนนซ์", "ตรวจรถเข้าใหม่", "ความรู้ / เอนเตอร์เทน"]
GURU_TOPICS = ["คอลแลป", "รับซื้อรถลูกค้า", "มุมมองรถ", "คุยกับลูกค้า"]
PLATE_TOPICS = ["ป้ายแถมรถ / กล่องสุ่มทายป้าย", "ขายป้ายทะเบียน", "พาส่องป้ายทะเบียน", "ดูป้ายลูกค้า", "ป้ายเลขเดียวกันคนละจังหวัด", "รูปสไลด์ป้าย + ราคา"]


def weeks_of(year, month, holidays):
    """[(week no, [shoot days], days the week would have without holidays)] Monday-Saturday, week 1 from the 1st."""
    out, cur = [], []
    for d in range(1, calendar.monthrange(year, month)[1] + 1):
        day = datetime.date(year, month, d)
        if day.weekday() == 6:
            continue
        if day.weekday() == 0 and cur:
            out.append(cur); cur = []
        cur.append(day)
    if cur:
        out.append(cur)
    return [(i + 1, [d for d in w if d not in holidays], len(w), w) for i, w in enumerate(out)]


def all_days(year, month, week_days):
    """Every day of the month that belongs to the week of these Monday-Saturday days (Monday-Sunday). A month that
    starts on a Sunday: that Sunday goes with week 1."""
    wk, first = week_days[0].isocalendar()[:2], week_days[0].day <= 2
    return [d for d in (datetime.date(year, month, n) for n in range(1, calendar.monthrange(year, month)[1] + 1))
            if d.isocalendar()[:2] == wk or (first and d < week_days[0])]


def topics_of(topics, ch, d):
    """The topics set for that channel on that weekday ("ขาย + ไฟแนนซ์" = two rows). The web counts 0 = Sunday."""
    t = str(((topics or {}).get(ch) or {}).get(str((d.weekday() + 1) % 7)) or "").strip()
    return [x.strip() for x in t.split("+") if x.strip()]


dayof = lambda r: r.get("shoot") or r.get("date") or ""


def spread(n, days):
    """n rows over the days as evenly as possible, earlier days first."""
    if not days:
        return []
    return sorted(days[i % len(days)] for i in range(n))


def scaled(n, full_days):
    return max(1, round(n * full_days / 6))


class Rot:
    """Hands out models in priority order, going round."""
    def __init__(self, models):
        self.models, self.i = list(models), 0

    def next(self, ok=lambda m: True):
        for k in range(len(self.models)):
            m = self.models[(self.i + k) % len(self.models)]
            if ok(m):
                self.i = (self.i + k + 1) % len(self.models)
                return m
        m = self.models[self.i % len(self.models)]
        self.i += 1
        return m


def shot_plates(cars):
    """Stock plates that the portal's plan table shows as shot or posted (read-only query)."""
    import re
    import plan_week
    rx = re.compile(json.loads((HERE / "templates.json").read_text(encoding="utf8"))["words"]["plateRegex"])
    con = plan_week.connect()
    try:
        rows = con.run("select plate, story, hook from dash_content_clip where shot or status = 'ลงแล้ว'")
    finally:
        con.close()
    stock, out = {c["plate"] for c in cars}, set()
    for r in rows:
        for m in rx.finditer(" ".join(str(x or "") for x in r)):
            p = re.sub(r"\s+", "", m.group(1))
            if p in stock:
                out.add(p)
    return out


def build(stock_file, shot_file, ym, holidays, cut_file=None, prev=None, cutoff="", topics=None):
    """prev + cutoff (weekly update): prev = the rows of the plan file in use. A row is kept as it is when its day is
    up to the cutoff, or when it is still right: a row without plates (topic + model only), or a row whose cars are
    all still ready to sell. Kept rows' plates count as used and the other rows are planned around them, so only rows
    whose cars left the lot, and rows that were waiting for plates, change."""
    year, month = int(ym[:4]), int(ym[5:7])
    title, cars = monitor_sheet.load(stock_file)
    shot = shot_file if isinstance(shot_file, set) else set(json.loads(Path(shot_file).read_text(encoding="utf8"))["shot"])
    fplates = lambda rs, ch: {x.strip() for r in rs if r["ch"] == ch for x in r["plate"].split(",") if x.strip()}
    in_stock, ready_now = {c["plate"] for c in cars}, {c["plate"] for c in cars if c["status"] == READY}

    def still_right(r):
        ps = [x.strip() for x in r["plate"].split(",") if x.strip()]
        if dayof(r) <= cutoff:
            return True
        if not ps:
            return not (r["ch"] == CH_SAN or (r["ch"] == CH_SALE and r["type"] == "ขาย"))        # those two were waiting for plates
        return all(p in (in_stock if r["type"].startswith("รถเข้าใหม่") else ready_now) for p in ps)

    def keys(rs):
        n = collections.Counter()
        for r in rs:
            k = (dayof(r), r["ch"], n[(dayof(r), r["ch"])])
            n[(dayof(r), r["ch"])] += 1
            yield k, r
    frozen, kept_keys, kept_ids = [], set(), set()
    for k, r in keys(prev or []):
        if still_right(r):
            frozen.append(r); kept_keys.add(k); kept_ids.add(r["id"])
    market = json.loads((HERE / "templates.json").read_text(encoding="utf8"))["marketModels"]
    meet = set(json.loads(Path(cut_file).read_text(encoding="utf8"))["plates"]) if cut_file else None
    for c in cars:                                          # "must fix fast": the team's price-cut list when given, else price below the first price
        c["cut"] = c["plate"] in meet if meet is not None else bool(c["priceFirst"] and c["price"] and c["price"] < c["priceFirst"])
    ready = [c for c in cars if c["status"] == READY]
    by_model = collections.defaultdict(list)
    for c in cars:
        by_model[c["model"]].append(c)
    rdy = lambda m: [c for c in ready if c["model"] == m]
    pct = lambda m: LEADS[m][1] / LEADS[m][0]
    push = sorted([m for m in market if m not in NO_EXTRA], key=pct)             # leads furthest from target first
    buy = sorted(market, key=lambda m: -LEADS[m][2])                               # most cars to buy first
    mark = lambda c: c["plate"] + (" (เคยถ่าย)" if c["plate"] in shot else "")
    info = lambda c: "%s ค้าง %s วัน ราคา %s%s%s" % (c["plate"], c["age"] if c["age"] is not None else "?", "{:,}".format(c["price"]) if c["price"] else "?",
                                                    " ลดจาก {:,}".format(c["priceFirst"]) if c["cut"] else "", " (เคยถ่าย)" if c["plate"] in shot else "")
    rows, used_sale, used_san, used_new = [], fplates(frozen, CH_SALE), fplates(frozen, CH_SAN), set()      # kept rows of the whole month count as used
    add = lambda wk, d, ch, typ, model="", plate="", count=1, host="", note="": rows.append(
        {"week": wk, "date": d.isoformat(), "kind": "post" if (topics or {}).get(ch) or ch in POST_PER_DAY else "shoot", "ch": ch, "type": typ, "model": model, "plate": plate, "count": count, "host": host, "note": note})
    rot = {CH_MAIN: Rot(push), CH_GURU: Rot(push), CH_888: Rot(push + [m for m in market if m in NO_EXTRA]), "fin": Rot(BOOKED_NOT_OUT + [m for m in push if m not in BOOKED_NOT_OUT]),
           "finmain": Rot(push[::-1]), "buy": Rot(buy[:5]), "buyguru": Rot(buy[:5][::-1]), "wait": Rot([m for m in market if len(by_model[m]) >= 3])}
    recent = collections.defaultdict(list)                 # channel -> models of its rows so far (a VS row holds two)

    def nextm(ch, name, also=lambda m: True):
        """Next model for a channel that carries a model only: never one used in that channel's last 2 rows."""
        block = set().union(*recent[ch][-2:]) if recent[ch] else set()
        m = rot[name].next(lambda x: x not in block and also(x))
        recent[ch].append({m})
        return m
    weeks = weeks_of(year, month, holidays)
    for wk, days, full, raw in weeks:
        first = wk == 1
        alld = all_days(year, month, raw)
        wdays = {d.isoformat() for d in alld}
        fz = [r for r in frozen if dayof(r) in wdays]
        fz_sale, fz_san = fplates(fz, CH_SALE), fplates(fz, CH_SAN)
        block, us0, un0, row0 = fz_sale | fz_san, set(used_sale), set(used_san), len(rows)
        # ---------- sale channel: only the 14 market models; a sale row = 1 model, 3 cars, 3 plates
        n_sale, n_fin, n_buy, n_cut = (6, 3, 1, 0) if first else (6, 2, 1, 1) if full >= 6 else (scaled(6, full), scaled(2, full), 1, 1)
        slots = [(d, t) for d in alld for t in topics_of(topics, CH_SALE, d)]        # by post date: what the daily topics ask for
        if slots:
            n_sale, n_fin, n_buy, n_cut = (sum(1 for _, t in slots if t == x) for x in ("ขาย", "ไฟแนนซ์", "รับซื้อ", "-"))
        fresh = lambda m: [c for c in rdy(m) if c["plate"] not in used_sale and c["plate"] not in block]
        order = lambda cs: sorted(cs, key=lambda c: (not c["cut"], c["plate"] in shot, -(c["age"] or 0)))   # price-cut cars first, then not yet shot, then longest in stock
        fz_models = {r["model"] for r in fz if r["ch"] == CH_SALE}
        fz_sale_models = {r["model"] for r in fz if r["ch"] == CH_SALE and r["type"] == "ขาย"}
        cand = sorted([m for m in market if fresh(m) and len(rdy(m)) >= 3 and m not in fz_sale_models], key=lambda m: (-min(3, len(fresh(m))), -sum(c["cut"] for c in fresh(m)[:9]) if first else 0,
                                                                     -sum(1 for c in fresh(m) if c["plate"] not in shot), pct(m) if m not in NO_EXTRA else 9))
        sale_models = cand[:n_sale]
        week_sale_plates, sale_rows = set(fz_sale), []
        for m in sale_models:
            pick = order(fresh(m))[:3]
            if len(pick) < 3:                                    # top up with cars already used this month, oldest first
                extra = [c for c in sorted(rdy(m), key=lambda c: -(c["age"] or 0)) if c not in pick and c["plate"] not in block][:3 - len(pick)]
                pick += extra
            again = {c["plate"] for c in pick if c["plate"] in used_sale}
            mk = lambda c: c["plate"] + (" (เคยถ่าย)" if c["plate"] in shot or c["plate"] in again else "")
            for c in pick:
                used_sale.add(c["plate"]); week_sale_plates.add(c["plate"])
            sale_rows.append(("ขาย", m, ", ".join(mk(c) for c in pick), len(pick), "เลือกจากสำเนาชีต Monitor: " + " · ".join(info(c) for c in pick)))
        taken = set(sale_models) | fz_models
        for _ in range(n_sale - len(sale_models)):                # no market model has an unshot ready car left: plates come with Monday's Monitor
            m = rot["wait"].next(lambda x: x not in taken)
            taken.add(m)
            sale_rows.append(("ขาย", m, "", 3, "รอเลือกทะเบียนจาก Monitor วันจันทร์ของสัปดาห์นั้น: รถพร้อมขายของรุ่นนี้ลงแผนครบแล้ว · พร้อมขาย %d คัน ซ่อมอยู่ %d คัน"
                              % (len(rdy(m)), sum(1 for c in by_model[m] if c["status"] == REPAIR))))
        for _ in range(n_fin):
            m = rot["fin"].next(lambda x: x not in taken) or rot["fin"].next()
            taken.add(m)
            sale_rows.append(("ไฟแนนซ์", m, "", 1, "ขายภาพรวมของรุ่น ไม่ล็อกทะเบียน · พร้อมขาย %d คัน จากสต็อก %d คัน" % (len(rdy(m)), len(by_model[m]))))
        for _ in range(n_buy):
            m = rot["buy"].next(lambda x: x not in taken)
            taken.add(m)
            sale_rows.append(("รับซื้อ", m, "", 1, "ต้องเติมรถ +%d คัน · พร้อมขาย %d คัน" % (LEADS[m][2], len(rdy(m)))))
        for _ in range(n_cut):
            cut = sorted([c for c in ready if c["cut"] and c["model"] in market], key=lambda c: -(c["age"] or 0))
            sale_rows.append(("รวมปรับราคา / รถค้าง", "รวมหลายรุ่น", "", 1, "รถทำตลาดที่ลดราคาแล้วและพร้อมขาย %d คัน ค้างนานสุด: %s" % (len(cut), " · ".join(c["model"] + " " + c["plate"] for c in cut[:5]))))
        # sale rows first in the week, then the rest, spread over the days
        if slots:
            for d, t in slots:
                typ, m, plate, cnt, note = next((x for x in sale_rows if x[0] == t), (t, "", "", 1, ""))
                if (typ, m, plate, cnt, note) in sale_rows:
                    sale_rows.remove((typ, m, plate, cnt, note))
                add(wk, d, CH_SALE, typ, m, plate, cnt, "แซน" if typ == "ขาย" else "", note)
        else:
            for i, (typ, m, plate, cnt, note) in enumerate(sale_rows if days else []):
                add(wk, days[i % len(days)], CH_SALE, typ, m, plate, cnt, "แซน" if typ == "ขาย" else "", note)
        # ---------- San: 1 car 1 clip, plate locked, never a plate the sale channel uses this week
        n = scaled(PER_WEEK[CH_SAN], full)
        san_days = days
        if CH_SAN in POST_PER_DAY:                            # every day of the week, Sundays and holidays too
            n, san_days = POST_PER_DAY[CH_SAN] * len(alld), alld
        newin = sorted([c for c in cars if c["status"] == REPAIR and c["model"] in market and len(rdy(c["model"])) * 50 < LEADS[c["model"]][0] / 2
                        and c["plate"] not in used_san and (c["age"] or 999) <= 45], key=lambda c: c["age"] or 0)[:0 if first else 2]   # week 1 is for price-cut cars
        pool = sorted([c for c in ready if c["plate"] not in used_san and c["plate"] not in week_sale_plates and c["plate"] not in block and c["model"] not in ("Benz", "Vellfire", "Series-")],
                      key=lambda c: (not (c["cut"] and c["model"] not in market), not c["cut"], c["model"] != "Xpander", c["plate"] in shot, -(c["age"] or 0)))        # price-cut cars first until all are done
        pick = [(c, "รถเข้าใหม่ (ถ่ายเดี่ยว)") for c in newin] + [(c, "รีวิวรอบคัน") for c in pool[:max(0, n - len(newin))]]
        for d, (c, typ) in zip(spread(n, san_days), pick):
            used_san.add(c["plate"])
            add(wk, d, CH_SAN, typ, c["model"], mark(c), 1, "แซน", ("ยังซ่อมอยู่ ใช้อัปเดตรถเข้าใหม่เท่านั้น · " if c["status"] != READY else "") + info(c))
        for d in spread(n, san_days)[len(pick):]:                 # always n rows a week, so every row keeps its place (and its id) between updates
            add(wk, d, CH_SAN, "รีวิวรอบคัน", "", "", 1, "แซน", "รถพร้อมขายที่ยังไม่ได้ลงแซนเดือนนี้หมดแล้ว รอ Monitor วันจันทร์เลือกคันเพิ่ม")
        # ---------- channels that carry a model only
        tp = MAIN_TOPICS[:scaled(PER_WEEK[CH_MAIN], full)] if full < 6 else MAIN_TOPICS
        by_topic = lambda ch: [(d, t) for d in alld for t in topics_of(topics, ch, d)]
        for d, typ in by_topic(CH_MAIN) or zip(spread(len(tp), days), tp):
            if typ == "ตรวจรถเข้าใหม่":
                mblock = set().union(*recent[CH_MAIN][-2:]) if recent[CH_MAIN] else set()
                c = next(iter(sorted([c for c in cars if c["model"] in market and c["model"] not in mblock and (c["age"] or 999) <= 45 and c["plate"] not in used_new], key=lambda c: c["age"] or 0)), None)
                if c:
                    used_new.add(c["plate"]); recent[CH_MAIN].append({c["model"]})
                add(wk, d, CH_MAIN, typ, c["model"] if c else nextm(CH_MAIN, CH_MAIN), "", 1, "", "ใช้รถที่เพิ่งเข้า เช่น " + info(c) if c else "")
            elif typ.lower() == "vs":
                pre = set().union(*recent[CH_MAIN][-2:]) if recent[CH_MAIN] else set()
                a = nextm(CH_MAIN, CH_MAIN); b = nextm(CH_MAIN, CH_MAIN, lambda x: x != a and x not in pre)
                recent[CH_MAIN][-2:] = [{a, b}]
                add(wk, d, CH_MAIN, typ, a + " vs " + b, "", 1, "", "CTA ขายรุ่นภาพรวม")
            else:
                add(wk, d, CH_MAIN, typ, nextm(CH_MAIN, "finmain" if typ.lower() in ("ไฟแนนซ์", "finance") else CH_MAIN), "", 1, "", "CTA ขายรุ่นภาพรวม")
        tg = GURU_TOPICS[:scaled(PER_WEEK[CH_GURU], full)] if full < 6 else GURU_TOPICS
        for d, typ in by_topic(CH_GURU) or zip(spread(len(tg), days), tg):
            m = nextm(CH_GURU, "buyguru" if typ.startswith("รับซื้อ") else CH_GURU)
            add(wk, d, CH_GURU, typ, m, "", 1, "บอส", ("ต้องเติมรถ +%d คัน" % LEADS[m][2]) if typ.startswith("รับซื้อ") else "CTA ขายรุ่นภาพรวม · Lead %d/%d" % (LEADS[m][1], LEADS[m][0]))
        for d in spread(scaled(PER_WEEK[CH_888], full), days):
            add(wk, d, CH_888, "ตัดไฮไลต์ไลฟ์", nextm(CH_888, CH_888), "", 1, "", "")
        tpl = PLATE_TOPICS[:scaled(PER_WEEK[CH_PLATE], full)] if full < 6 else PLATE_TOPICS
        for d, typ in by_topic(CH_PLATE) or zip(spread(len(tpl), days), tpl):
            add(wk, d, CH_PLATE, typ, "", "", 1, "", "")
        if prev:                                              # kept rows keep their own plates; what was planned over them here is dropped again
            later = [{"ch": r["ch"], "plate": r["plate"].replace(" (เคยถ่าย)", "")} for k, r in keys(rows[row0:]) if k not in kept_keys]
            used_sale, used_san = us0 | fz_sale | fplates(later, CH_SALE), un0 | fz_san | fplates(later, CH_SAN)
    # ---------- boss live: every Thursday, one model per round, models whose leads are furthest from target and have cars
    lives, lr = [], Rot([m for m in push if len(by_model[m]) >= 4])
    for wk, days, _, _ in weeks:
        for d in days:
            if d.weekday() == 3:
                m = lr.next()
                lives.append({"date": d.isoformat(), "ch": CH_GURU, "model": m, "note": "ไลฟ์บอสวันพฤหัส · Lead %d/%d · สต็อก %d คัน" % (LEADS[m][1], LEADS[m][0], len(by_model[m]))})
    order_ch = [CH_SALE, CH_SAN, CH_MAIN, CH_GURU, CH_888, CH_PLATE]
    rows = [r for _, r in sorted(enumerate(rows), key=lambda x: (x[1]["date"], order_ch.index(x[1]["ch"]), x[0]))]
    for i, r in enumerate(rows):                           # the id is the row's place in the month, the same from one update to the next
        r["id"] = "m%s-%d" % (r["date"][5:7] + r["date"][8:10], i)
    return {"title": title, "month": ym, "weeks": [(w, [d.isoformat() for d in all_days(year, month, raw)], f) for w, _, f, raw in weeks],
            "shootDays": [d.isoformat() for _, ds, _, _ in weeks for d in ds], "rows": rows, "lives": lives, "kept": sorted(kept_ids),
            "push": push, "buy": buy[:5], "cars": len(cars), "ready": len(ready), "cut": sum(c["cut"] for c in cars), "shot": len(shot),
            "readyByModel": {m: (len(rdy(m)), len(by_model[m])) for m in market}}


def check(p):
    """The guide's checklist as tests. Returns a list of problems (empty = fine)."""
    bad, rows = [], p["rows"]
    plates = lambda r: [x.replace(" (เคยถ่าย)", "").strip() for x in r["plate"].split(",") if x.strip()]
    for w, _, _ in p["weeks"]:
        wr = [r for r in rows if r["week"] == w]
        sale = {x for r in wr if r["ch"] == CH_SALE for x in plates(r)}
        san = [x for r in wr if r["ch"] == CH_SAN for x in plates(r)]
        if sale & set(san):
            bad.append("W%d ทะเบียนแซนชนช่องขาย: %s" % (w, ", ".join(sorted(sale & set(san)))))
        sm = [r["model"] for r in wr if r["ch"] == CH_SALE and r["type"] == "ขาย"]
        if len(sm) != len(set(sm)):
            bad.append("W%d ช่องขายมีรุ่นขายซ้ำ" % w)
    san_all = [x for r in rows if r["ch"] == CH_SAN for x in plates(r)]
    if len(san_all) != len(set(san_all)):
        bad.append("ช่องแซนมีทะเบียนซ้ำในเดือน")
    for ch in (CH_MAIN, CH_GURU, CH_888):
        ms = [set(r["model"].split(" vs ")) for r in rows if r["ch"] == ch and r["model"]]
        if any(ms[i] & ms[j] for i in range(len(ms)) for j in (i + 1, i + 2) if j < len(ms)):
            bad.append("%s มีรุ่นซ้ำใน 3 คลิปติดกัน" % ch)
    days = set(p["shootDays"])
    if any(r.get("kind") != "post" and r["date"] not in days for r in rows):
        bad.append("มีแถวตกวันหยุดหรือวันอาทิตย์")
    if any(r["ch"] == CH_SALE and r["type"] == "ขาย" and r["plate"] and len(plates(r)) != r["count"] for r in rows):
        bad.append("แถวขายมีจำนวนทะเบียนไม่ตรงจำนวนคลิป")
    return bad


def markdown(p):
    th = lambda s: "%s %d" % (DOW[datetime.date.fromisoformat(s).weekday()], int(s[8:]))
    o = ["# แผนคอนเท้น ธ.ค. 69 (ร่าง รอทีมตรวจ)", "",
         "ที่มา: สำเนาชีต Monitor ในโฟลเดอร์ Drive `2026-12-01 · ยอดจบ พ.ย. 69` (รถ %d คัน พร้อมขาย %d คัน ลดราคาแล้ว %d คัน) และตัวเลขสิ้นเดือน พ.ย. " % (p["cars"], p["ready"], p["cut"]), "",
         "วันที่ในตาราง: ช่องขายบอส หลัก Guru ทะเบียน (ตามหัวข้อประจำวัน) และช่องแซน (วันละ 2 คลิป) = **วันโพสต์** มีทุกวันรวมอาทิตย์และวันหยุด · ช่อง 888 = **วันถ่าย** (จันทร์ถึงเสาร์ ไม่รวมวันหยุด)", ""]
    chs = [CH_SALE, CH_SAN, CH_MAIN, CH_GURU, CH_888, CH_PLATE]
    clips = lambda rs: sum(r["count"] for r in rs)
    o += ["## สรุปจำนวนคลิปต่อสัปดาห์", "", "| ช่อง | " + " | ".join("W%d (%s)" % (w, "–".join([str(int(ds[0][8:])), str(int(ds[-1][8:]))])) for w, ds, _ in p["weeks"]) + " | รวม |",
          "|---|" + "---|" * (len(p["weeks"]) + 1)]
    for ch in chs:
        o.append("| %s | " % ch + " | ".join(str(clips([r for r in p["rows"] if r["ch"] == ch and r["week"] == w])) for w, _, _ in p["weeks"]) + " | **%d** |" % clips([r for r in p["rows"] if r["ch"] == ch]))
    o += ["| **รวม** | " + " | ".join(str(clips([r for r in p["rows"] if r["week"] == w])) for w, _, _ in p["weeks"]) + " | **%d** |" % clips(p["rows"]), ""]
    o += ["## ไลฟ์บอส (ทุกวันพฤหัส)", "", "| วัน | รุ่น | เหตุผล |", "|---|---|---|"] + ["| %s ธ.ค. | %s | %s |" % (th(l["date"]), l["model"], l["note"]) for l in p["lives"]] + [""]
    for w, ds, _ in p["weeks"]:
        o += ["## Week %d · %s ถึง %s ธ.ค." % (w, th(ds[0]), th(ds[-1])), ""]
        for ch in chs:
            rs = [r for r in p["rows"] if r["week"] == w and r["ch"] == ch]
            if not rs:
                continue
            o += ["### %s (%d คลิป)" % (ch, clips(rs)), "", "| %s | หัวข้อ | รุ่น | ทะเบียน | คลิป | พิธีกร | หมายเหตุ |" % ("วันโพสต์" if rs[0].get("kind") == "post" else "วันถ่าย"), "|---|---|---|---|---|---|---|"]
            o += ["| %s | %s | %s | %s | %d | %s | %s |" % (th(r["date"]), r["type"], r["model"] or "-", r["plate"] or "-", r["count"], r["host"] or "-", r["note"] or "") for r in rs] + [""]
    o += ["## ปฏิทินรายวัน (จำนวนคลิปต่อวัน: วันโพสต์ของ ขายบอส แซน หลัก Guru ทะเบียน · วันถ่ายของ 888)", "", "| วัน | " + " | ".join(chs) + " | รวม |", "|---|" + "---|" * (len(chs) + 1)]
    for _, ds, _ in p["weeks"]:
        for d in ds:
            dr = [r for r in p["rows"] if r["date"] == d]
            o.append("| %s | " % th(d) + " | ".join(str(clips([r for r in dr if r["ch"] == ch]) or "-") for ch in chs) + " | %d |" % clips(dr))
    return "\n".join(o) + "\n"


def payload(p, holidays=(), prev=None, cutoff=""):
    """The plan as the file the web imports (plans/month-YYYY-MM.json). Plates go in the plate field without marks.
    With prev, every row the build decided to keep is taken from prev unchanged (same id = same place in the month)."""
    rows = []
    for r in p["rows"]:
        rows.append({"id": r["id"], "date" if r.get("kind") == "post" else "shoot": r["date"], "ch": r["ch"], "type": r["type"][:40],
                     "model": "" if r["model"] == "รวมหลายรุ่น" else r["model"], "plate": r["plate"].replace(" (เคยถ่าย)", ""), "note": r["note"][:600],
                     "host": r["host"], "count": r["count"] if r["count"] > 1 else None})
    old = {r["id"]: r for r in (prev or {}).get("rows", [])}
    kept = set(p.get("kept") or [])
    rows = [old[r["id"]] if r["id"] in kept and r["id"] in old else r for r in rows]
    # a sale row still waiting for plates keeps the model it already had (no point changing a placeholder every week),
    # unless that model now has a sale row with plates in the same week
    wk = lambda r: datetime.date.fromisoformat(dayof(r)).isocalendar()[:2]
    waiting = lambda r: r["ch"] == CH_SALE and r["type"] == "ขาย" and not r["plate"]
    for i, r in enumerate(rows):
        o = old.get(r["id"])
        if o and waiting(r) and waiting(o) and not any(x["model"] == o["model"] for x in rows if x is not r and x["ch"] == CH_SALE and x["type"] == "ขาย" and wk(x) == wk(r)):
            rows[i] = o
    lives = [next((x for x in (prev or {}).get("lives", []) if x["date"] == l["date"]), l) if prev else l for l in p["lives"]]
    return {"month": p["month"], "source": p["title"][:120], "holidays": sorted(str(h) for h in holidays), "rows": rows, "lives": lives}


SPLIT_STEP = 300   # the 2nd and 3rd car of a sale row get the row's own number + 300 and + 600 (ids stay m{MMDD}-{1..3 digits})


def split_cars(rows):
    """One clip per car: a sale row that holds several plates becomes one row per plate. The first plate keeps the row's id
    (so the row already on the calendar turns into the first car); the others get new ids and name the row they came from in "of"."""
    out = []
    for r in rows:
        ps = [x.strip() for x in (r.get("plate") or "").split(",") if x.strip()]
        n = int(r["id"].split("-")[1])
        if r["ch"] != CH_SALE or r["type"] != "ขาย" or not 2 <= len(ps) <= 3 or r.get("of") or n >= SPLIT_STEP:
            out.append(r); continue
        head, sep, body = r["note"].partition(": ")
        parts = body.split(" · ")
        own = sep and len(parts) == len(ps) and all(x.startswith(p) for x, p in zip(parts, ps))   # the note has one part per car
        for j, pl in enumerate(ps):
            x = dict(r, plate=pl, count=None, note=head + sep + parts[j] if own else r["note"])
            if j:
                x["id"], x["of"] = "%s-%d" % (r["id"].split("-")[0], n + SPLIT_STEP * j), r["id"]
            out.append(x)
    return out


def join_cars(rows):
    """The opposite of split_cars: the rows of one sale slot become one row again (the weekly update plans by slot)."""
    kids = collections.defaultdict(list)
    for r in rows:
        if r.get("of"):
            kids[r["of"]].append(r)
    out = []
    for r in rows:
        if r.get("of"):
            continue
        ks = kids.get(r["id"])
        if ks:
            allr = [r] + ks
            heads = {x["note"].partition(": ")[0] for x in allr}
            note = (heads.pop() + ": " + " · ".join(x["note"].partition(": ")[2] for x in allr)) if len(heads) == 1 and all(": " in x["note"] for x in allr) else r["note"]
            r = dict(r, plate=", ".join(x["plate"] for x in allr), count=len(allr), note=note[:600])
        out.append(r)
    return out


def update(stock_file, opts):
    """The weekly update. Returns nothing; prints what changed."""
    import subprocess
    import app
    import plan_rows
    import plan_week
    today = datetime.datetime.now(plan_week.BKK).date()
    ym = today.isoformat()[:7]
    repo = Path(os.environ.get("OXLET_PUBLISH_REPO") or HERE.parent)
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    git = lambda *a: subprocess.run(["git", "-C", str(repo)] + list(a), capture_output=True, text=True, encoding="utf8", errors="replace", env=env, timeout=120)
    if (repo / ".git").exists():
        git("pull", "-q", "--ff-only", "origin", "main")
    f = repo / "plans" / ("month-%s.json" % ym)
    if not f.exists():
        print("ยังไม่มีแผนเดือน %s (%s) จึงไม่มีอะไรให้อัปเดต ต้องวางแผนเดือนใหม่ตามคู่มือก่อน" % (ym, f)); return
    prev = json.loads(f.read_text(encoding="utf-8-sig"))
    prev["rows"] = join_cars(prev["rows"])                    # the file has one row per car; the plan is made per slot
    hol = {datetime.date.fromisoformat(x) for x in prev.get("holidays", [])}
    title, cars = monitor_sheet.load(stock_file)
    if len(cars) < 100:
        print("ไฟล์สต็อกมีรถแค่ %d คัน น่าจะอ่านชีตไม่ครบ ไม่อัปเดตแผน" % len(cars)); return
    cutoff = today.isoformat()
    topics = (app.get_doc("config", "weekly") or {}).get("topics") or {}
    p = build(stock_file, shot_plates(cars), ym, hol, None, prev["rows"], cutoff, topics)
    pay = payload(p, hol, prev, cutoff)
    if [r["id"] for r in pay["rows"]] != [r["id"] for r in prev["rows"]]:
        print("โครงแผนไม่ตรงกับไฟล์เดิม (จำนวนแถวต่อวันเปลี่ยน) ไม่อัปเดตแผน ให้คนตรวจก่อน"); return
    old = {r["id"]: r for r in prev["rows"]}
    key = lambda r: (r["type"], r["model"], r["plate"])
    changed = [r for r in pay["rows"] if key(r) != key(old[r["id"]])]
    if any(dayof(r) <= cutoff for r in changed):
        print("พบแถวของวันที่ผ่านมาแล้วเปลี่ยน ไม่อัปเดตแผน"); return
    print(title)
    print("แผนเดือน %s · คงแถวถึงวันที่ %s ไว้ตามเดิม · รถในชีต %d คัน พร้อมขาย %d คัน · ทะเบียนที่ถ่ายแล้ว %d คัน" % (ym, cutoff, p["cars"], p["ready"], p["shot"]))
    print("แถวที่เปลี่ยน %d จาก %d แถว (เฉพาะวันหลังวันนี้)" % (len(changed), len(pay["rows"])))
    for r in changed:
        o = old[r["id"]]
        print("  %s %-12s %s | %s | %s   (เดิม: %s | %s)" % (dayof(r)[5:], r["ch"], r["type"], r["model"] or "-", r["plate"] or "-", o["model"] or "-", o["plate"] or "-"))
    bad = check(dict(p, rows=[dict(r, kind="post" if r.get("date") else "shoot", date=dayof(r), week=next(w for w, ds, _ in p["weeks"] if dayof(r) in ds), count=r["count"] or 1) for r in pay["rows"]]))
    clash = [b for b in bad if "ชน" in b or "วันหยุด" in b]
    print("ตรวจตามคู่มือ:", " · ".join(bad) if bad else "ผ่านทุกข้อ")
    if clash:
        print("มีข้อที่ต้องให้คนตรวจ ไม่อัปเดตแผน"); return
    pay = dict(pay, rows=split_cars(pay["rows"]))
    text = json.dumps(pay, ensure_ascii=False, indent=1) + "\n"
    if "write" in opts:
        month, rows, lives = plan_rows.clean_month(pay, (app.get_doc("config", "main") or {}).get("channels") or [])
        have = {d["id"]: d["data"] for d in app.list_col("clips")[0]}
        have_lives = {d["id"]: d["data"] for d in app.list_col("lives")[0]}
        print("ปฏิทินในเครื่องนี้: เพิ่ม %d · อัปเดต %d · ไม่แตะ %d · เอาออก %d · ไลฟ์เพิ่ม %d" % plan_rows.apply_month(month, rows, lives, have, have_lives, app.set_doc, app.delete_doc, cutoff))
    if "publish" in opts:
        if not (repo / ".git").exists():
            print("ไม่พบ git repo ที่ %s จึงส่งขึ้น GitHub ไม่ได้" % repo); return
        rel = "plans/month-%s.json" % ym
        f.write_text(text, encoding="utf8", newline="\n")
        git("add", "--", rel)
        if git("diff", "--cached", "--quiet", "--", rel).returncode == 0:
            print("แผนเดือนเหมือนที่อยู่บน GitHub แล้ว ไม่ต้องส่ง"); return
        c = git("commit", "-q", "-m", "อัปเดตแผนคอนเท้นเดือน %s จาก Monitor วันที่ %s (เฉพาะวันหลังวันนี้)" % (ym, cutoff), "--", rel)
        if c.returncode != 0:
            print("commit ไม่สำเร็จ: " + (c.stderr or c.stdout).strip()[:200]); return
        r = git("push", "origin", "HEAD:main")
        print("ส่งแผนเดือนขึ้น GitHub แล้ว เว็บจริงจะนำเข้าเองภายใน 1 ถึง 2 นาที" if r.returncode == 0 else "push ไม่สำเร็จ (แผนยังไม่ขึ้นเว็บจริง): " + (r.stderr or r.stdout).strip()[-300:])


def main(argv):
    if len(argv) >= 3 and argv[1] == "update":
        update(argv[2], argv[3:]); return
    if len(argv) < 4:
        print(__doc__); return
    hol = {datetime.date.fromisoformat(x) for x in (argv[4].split(",") if len(argv) > 4 and argv[4] else [])}
    import app
    p = build(argv[1], argv[2], argv[3], hol, argv[6] if len(argv) > 6 else None, topics=(app.get_doc("config", "weekly") or {}).get("topics") or {})
    bad = check(p)
    out = Path(argv[5]) if len(argv) > 5 else HERE / "data" / "monitor"
    out.mkdir(parents=True, exist_ok=True)
    (out / ("month-%s.json" % p["month"])).write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf8")
    (out / ("แผนคอนเท้น-%s-ร่าง.md" % p["month"])).write_text(markdown(p), encoding="utf8")
    (out / ("month-%s.plan.json" % p["month"])).write_text(json.dumps((lambda y: dict(y, rows=split_cars(y["rows"])))(payload(p, hol)), ensure_ascii=False, indent=1) + "\n", encoding="utf8", newline="\n")
    print(p["title"])
    print("weeks", [(w, ds[0][8:] + "-" + ds[-1][8:], f) for w, ds, f in p["weeks"]])
    c = collections.Counter()
    for r in p["rows"]:
        c[r["ch"]] += r["count"]
    print("clips", dict(c), "rows", len(p["rows"]))
    print("push", p["push"]); print("lives", [(l["date"], l["model"]) for l in p["lives"]])
    for r in p["rows"]:
        if r["ch"] == CH_SALE:
            print("W%d %s %s %-10s %-14s %s" % (r["week"], r["date"][8:], DOW[datetime.date.fromisoformat(r["date"]).weekday()], r["type"], r["model"], r["plate"]))
    print("CHECK:", bad or "ผ่านทุกข้อ")


if __name__ == "__main__":
    main(sys.argv)

# -*- coding: utf-8 -*-
"""Monthly content plan for every channel, following the team's guide in Drive
("02_คู่มือวางคอนเท้นรายเดือน_สำหรับAI.md", folder "Monitor → วางคอนเท้น").  Draft only: prints / saves a table, writes nothing
to any calendar.

  python plan_month.py <stock copy .json> <shot plates .json> 2026-12 [holiday,holiday] [out folder] [price-cut list .json]

Inputs that change every month are at the top (LEADS = section 1 of 01_สรุปตัวเลขสิ้นเดือน.md of the month that just ended).
Dates in the plan are SHOOT dates. Weeks are Monday-Saturday, week 1 starts on the 1st.
"""
import calendar
import collections
import datetime
import json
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
    return [(i + 1, [d for d in w if d not in holidays], len(w)) for i, w in enumerate(out)]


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


def build(stock_file, shot_file, ym, holidays, cut_file=None):
    year, month = int(ym[:4]), int(ym[5:7])
    title, cars = monitor_sheet.load(stock_file)
    shot = set(json.loads(Path(shot_file).read_text(encoding="utf8"))["shot"])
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
    rows, used_sale, used_san, used_new = [], set(), set(), set()
    add = lambda wk, d, ch, typ, model="", plate="", count=1, host="", note="": rows.append(
        {"week": wk, "date": d.isoformat(), "ch": ch, "type": typ, "model": model, "plate": plate, "count": count, "host": host, "note": note})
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
    for wk, days, full in weeks:
        first = wk == 1
        # ---------- sale channel: only the 14 market models; a sale row = 1 model, 3 cars, 3 plates
        n_sale, n_fin, n_buy, n_cut = (6, 3, 1, 0) if first else (6, 2, 1, 1) if full >= 6 else (scaled(6, full), scaled(2, full), 1, 1)
        fresh = lambda m: [c for c in rdy(m) if c["plate"] not in used_sale]
        order = lambda cs: sorted(cs, key=lambda c: (not c["cut"], c["plate"] in shot, -(c["age"] or 0)))   # price-cut cars first, then not yet shot, then longest in stock
        cand = sorted([m for m in market if fresh(m) and len(rdy(m)) >= 3], key=lambda m: (-min(3, len(fresh(m))), -sum(c["cut"] for c in fresh(m)[:9]) if first else 0,
                                                                     -sum(1 for c in fresh(m) if c["plate"] not in shot), pct(m) if m not in NO_EXTRA else 9))
        sale_models = cand[:n_sale]
        week_sale_plates, sale_rows = set(), []
        for m in sale_models:
            pick = order(fresh(m))[:3]
            if len(pick) < 3:                                    # top up with cars already used this month, oldest first
                extra = [c for c in sorted(rdy(m), key=lambda c: -(c["age"] or 0)) if c not in pick][:3 - len(pick)]
                pick += extra
            again = {c["plate"] for c in pick if c["plate"] in used_sale}
            mk = lambda c: c["plate"] + (" (เคยถ่าย)" if c["plate"] in shot or c["plate"] in again else "")
            for c in pick:
                used_sale.add(c["plate"]); week_sale_plates.add(c["plate"])
            sale_rows.append(("ขาย", m, ", ".join(mk(c) for c in pick), len(pick), "เลือกจากสำเนาชีต Monitor: " + " · ".join(info(c) for c in pick)))
        taken = set(sale_models)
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
        for i, (typ, m, plate, cnt, note) in enumerate(sale_rows):
            add(wk, days[i % len(days)], CH_SALE, typ, m, plate, cnt, "แซน" if typ == "ขาย" else "", note)
        # ---------- San: 1 car 1 clip, plate locked, never a plate the sale channel uses this week
        n = scaled(PER_WEEK[CH_SAN], full)
        newin = sorted([c for c in cars if c["status"] == REPAIR and c["model"] in market and len(rdy(c["model"])) * 50 < LEADS[c["model"]][0] / 2
                        and c["plate"] not in used_san and (c["age"] or 999) <= 45], key=lambda c: c["age"] or 0)[:0 if first else 2]   # week 1 is for price-cut cars
        pool = sorted([c for c in ready if c["plate"] not in used_san and c["plate"] not in week_sale_plates and c["model"] not in ("Benz", "Vellfire", "Series-")],
                      key=lambda c: (not (c["cut"] and c["model"] not in market), not c["cut"], c["model"] != "Xpander", c["plate"] in shot, -(c["age"] or 0)))        # price-cut cars first until all are done
        pick = [(c, "รถเข้าใหม่ (ถ่ายเดี่ยว)") for c in newin] + [(c, "รีวิวรอบคัน") for c in pool[:max(0, n - len(newin))]]
        for d, (c, typ) in zip(spread(len(pick), days), pick):
            used_san.add(c["plate"])
            add(wk, d, CH_SAN, typ, c["model"], mark(c), 1, "แซน", ("ยังซ่อมอยู่ ใช้อัปเดตรถเข้าใหม่เท่านั้น · " if c["status"] != READY else "") + info(c))
        if len(pick) < n:
            add(wk, days[-1], CH_SAN, "รีวิวรอบคัน", "", "", n - len(pick), "แซน", "รถพร้อมขายที่ยังไม่ได้ลงแซนเดือนนี้หมดแล้ว รอ Monitor วันจันทร์เลือกคันเพิ่ม")
        # ---------- channels that carry a model only
        tp = MAIN_TOPICS[:scaled(PER_WEEK[CH_MAIN], full)] if full < 6 else MAIN_TOPICS
        for d, typ in zip(spread(len(tp), days), tp):
            if typ == "ตรวจรถเข้าใหม่":
                c = next(iter(sorted([c for c in cars if c["model"] in market and (c["age"] or 999) <= 45], key=lambda c: (c["age"] or 0, c["plate"] in used_san))), None)
                block = set().union(*recent[CH_MAIN][-2:]) if recent[CH_MAIN] else set()
                c = next(iter(sorted([c for c in cars if c["model"] in market and c["model"] not in block and (c["age"] or 999) <= 45 and c["plate"] not in used_new], key=lambda c: c["age"] or 0)), None)
                if c:
                    used_new.add(c["plate"]); recent[CH_MAIN].append({c["model"]})
                add(wk, d, CH_MAIN, typ, c["model"] if c else nextm(CH_MAIN, CH_MAIN), "", 1, "", "ใช้รถที่เพิ่งเข้า เช่น " + info(c) if c else "")
            elif typ == "VS":
                a = nextm(CH_MAIN, CH_MAIN); b = nextm(CH_MAIN, CH_MAIN, lambda x: x != a)
                recent[CH_MAIN][-2:] = [{a, b}]
                add(wk, d, CH_MAIN, typ, a + " vs " + b, "", 1, "", "CTA ขายรุ่นภาพรวม")
            else:
                add(wk, d, CH_MAIN, typ, nextm(CH_MAIN, "finmain" if typ == "ไฟแนนซ์" else CH_MAIN), "", 1, "", "CTA ขายรุ่นภาพรวม")
        tg = GURU_TOPICS[:scaled(PER_WEEK[CH_GURU], full)] if full < 6 else GURU_TOPICS
        for d, typ in zip(spread(len(tg), days), tg):
            m = nextm(CH_GURU, "buyguru" if typ.startswith("รับซื้อ") else CH_GURU)
            add(wk, d, CH_GURU, typ, m, "", 1, "บอส", ("ต้องเติมรถ +%d คัน" % LEADS[m][2]) if typ.startswith("รับซื้อ") else "CTA ขายรุ่นภาพรวม · Lead %d/%d" % (LEADS[m][1], LEADS[m][0]))
        for d in spread(scaled(PER_WEEK[CH_888], full), days):
            add(wk, d, CH_888, "ตัดไฮไลต์ไลฟ์", nextm(CH_888, CH_888), "", 1, "", "")
        tpl = PLATE_TOPICS[:scaled(PER_WEEK[CH_PLATE], full)] if full < 6 else PLATE_TOPICS
        for d, typ in zip(spread(len(tpl), days), tpl):
            add(wk, d, CH_PLATE, typ, "", "", 1, "", "")
    # ---------- boss live: every Thursday, one model per round, models whose leads are furthest from target and have cars
    lives, lr = [], Rot([m for m in push if len(by_model[m]) >= 4])
    for wk, days, _ in weeks:
        for d in days:
            if d.weekday() == 3:
                m = lr.next()
                lives.append({"date": d.isoformat(), "ch": CH_GURU, "model": m, "note": "ไลฟ์บอสวันพฤหัส · Lead %d/%d · สต็อก %d คัน" % (LEADS[m][1], LEADS[m][0], len(by_model[m]))})
    order_ch = [CH_SALE, CH_SAN, CH_MAIN, CH_GURU, CH_888, CH_PLATE]
    rows = [r for _, r in sorted(enumerate(rows), key=lambda x: (x[1]["date"], order_ch.index(x[1]["ch"]), x[0]))]
    return {"title": title, "month": ym, "weeks": [(w, [d.isoformat() for d in ds], f) for w, ds, f in weeks], "rows": rows, "lives": lives,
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
    days = {d for _, ds, _ in p["weeks"] for d in ds}
    if any(r["date"] not in days for r in rows):
        bad.append("มีแถวตกวันหยุดหรือวันอาทิตย์")
    if any(r["ch"] == CH_SALE and r["type"] == "ขาย" and r["plate"] and len(plates(r)) != r["count"] for r in rows):
        bad.append("แถวขายมีจำนวนทะเบียนไม่ตรงจำนวนคลิป")
    return bad


def markdown(p):
    th = lambda s: "%s %d" % (DOW[datetime.date.fromisoformat(s).weekday()], int(s[8:]))
    o = ["# แผนคอนเท้น ธ.ค. 69 (ร่าง รอทีมตรวจ)", "",
         "ที่มา: สำเนาชีต Monitor ในโฟลเดอร์ Drive `2026-12-01 · ยอดจบ พ.ย. 69` (รถ %d คัน พร้อมขาย %d คัน ลดราคาแล้ว %d คัน) และตัวเลขสิ้นเดือน พ.ย. วันที่ในตาราง = วันถ่าย" % (p["cars"], p["ready"], p["cut"]), ""]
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
            o += ["### %s (%d คลิป)" % (ch, clips(rs)), "", "| วันถ่าย | หัวข้อ | รุ่น | ทะเบียน | คลิป | พิธีกร | หมายเหตุ |", "|---|---|---|---|---|---|---|"]
            o += ["| %s | %s | %s | %s | %d | %s | %s |" % (th(r["date"]), r["type"], r["model"] or "-", r["plate"] or "-", r["count"], r["host"] or "-", r["note"] or "") for r in rs] + [""]
    o += ["## ปฏิทินรายวัน (จำนวนคลิปที่ถ่าย)", "", "| วัน | " + " | ".join(chs) + " | รวม |", "|---|" + "---|" * (len(chs) + 1)]
    for _, ds, _ in p["weeks"]:
        for d in ds:
            dr = [r for r in p["rows"] if r["date"] == d]
            o.append("| %s | " % th(d) + " | ".join(str(clips([r for r in dr if r["ch"] == ch]) or "-") for ch in chs) + " | %d |" % clips(dr))
    return "\n".join(o) + "\n"


def payload(p):
    """The plan as the file the web imports (plans/month-YYYY-MM.json). Plates go in the plate field without marks."""
    rows = []
    for i, r in enumerate(p["rows"]):
        rows.append({"id": "m%s-%d" % (r["date"][5:7] + r["date"][8:10], i), "shoot": r["date"], "ch": r["ch"], "type": r["type"][:40],
                     "model": "" if r["model"] == "รวมหลายรุ่น" else r["model"], "plate": r["plate"].replace(" (เคยถ่าย)", ""), "note": r["note"][:600],
                     "host": r["host"], "count": r["count"] if r["count"] > 1 else None})
    return {"month": p["month"], "source": p["title"][:120], "rows": rows, "lives": p["lives"]}


def main(argv):
    if len(argv) < 4:
        print(__doc__); return
    hol = {datetime.date.fromisoformat(x) for x in (argv[4].split(",") if len(argv) > 4 and argv[4] else [])}
    p = build(argv[1], argv[2], argv[3], hol, argv[6] if len(argv) > 6 else None)
    bad = check(p)
    out = Path(argv[5]) if len(argv) > 5 else HERE / "data" / "monitor"
    out.mkdir(parents=True, exist_ok=True)
    (out / ("month-%s.json" % p["month"])).write_text(json.dumps(p, ensure_ascii=False, indent=1), encoding="utf8")
    (out / ("แผนคอนเท้น-%s-ร่าง.md" % p["month"])).write_text(markdown(p), encoding="utf8")
    (out / ("month-%s.plan.json" % p["month"])).write_text(json.dumps(payload(p), ensure_ascii=False, indent=1) + "\n", encoding="utf8", newline="\n")
    print(p["title"])
    print("weeks", [(w, ds[0][8:] + "-" + ds[-1][8:], f) for w, ds, f in p["weeks"]])
    c = collections.Counter()
    for r in p["rows"]:
        c[r["ch"]] += r["count"]
    print("clips", dict(c), "rows", len(p["rows"]))
    print("push", p["push"]); print("lives", [(l["date"], l["model"]) for l in p["lives"]])
    for r in p["rows"]:
        if r["ch"] == CH_SALE:
            print("W%d %s %-22s %-14s %s" % (r["week"], r["date"][8:], r["type"], r["model"], r["plate"]))
    print("CHECK:", bad or "ผ่านทุกข้อ")


if __name__ == "__main__":
    main(sys.argv)

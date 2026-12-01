"""Oxlet Grow: turn this week's rows of the portal content plan into ready scripts.
Each plan row picks a proven formula from data/templates.json by clip type, a real car from stock, and gets the three-circle reasons:
us (our own numbers), competitor (what worked for others), trend (TikTok hashtag data). No network access.
ASCII-only code: all Thai text lives in templates.json."""
import re


def norm(s):
    return re.sub(r"\s+", " ", (s or "")).strip()


def short_name(name):
    n = re.sub(r"\bMY\d+\b", "", name or "")
    n = re.sub(r"\(.*?\)", "", n)
    return norm(n)


def money(n):
    return "{:,}".format(int(n)) if n else ""


def build(own, stock, stock_prev, models, trend, T, channels, clips):
    W = T["words"]
    plan = (own or {}).get("planWeek") or {}
    ready = [c for c in (stock or {}).get("cars", []) if c.get("status") == W["ready"] and c.get("price")]
    prev = {}
    for c in (stock_prev or {}).get("cars", []):
        prev.setdefault(c["name"], []).append(c.get("price"))
    count = {}
    for c in ready:
        count[c["name"]] = count.get(c["name"], 0) + 1
    drops = sorted([dict(c, old=prev[c["name"]][0]) for c in ready
                    if count[c["name"]] == 1 and len(prev.get(c["name"], [])) == 1 and prev[c["name"]][0] and c["price"] < prev[c["name"]][0]],
                   key=lambda c: c["price"] - c["old"])
    mrow = {m["name"]: m for m in (models or {}).get("models", [])}
    tags = {t["name"]: t for t in (trend or {}).get("tags", [])}
    chan = {c["handle"]: c for c in channels}
    sav_rx = re.compile(W["savingRegex"])
    cars_db = (own or {}).get("cars") or {}
    plate_rx = re.compile(W["plateRegex"])
    today = (plan.get("today") or "")[:10]

    def clean_name(n):
        g = re.match(r"\s*\(([A-D])\)", n or "")
        n = re.sub(r"\((?:[A-D]|T|S|\d+\.\d+|\d+/\d+)\)", " ", n or "")
        return norm(n), (g.group(1) if g else "")

    def days_since(d):
        try:
            a, b = [int(x) for x in today.split("-")], [int(x) for x in d.split("-")]
            import datetime as _dt
            return (_dt.date(*a) - _dt.date(*b)).days
        except (ValueError, TypeError):
            return None
    used, used_by = set(), {}

    def cars_for(model):
        if model not in mrow and model not in T["aliases"]:
            return []
        rx = re.compile(T["aliases"].get(model) or re.escape(model.lower()), re.I)
        return [c for c in ready if rx.search(c["name"].lower())]

    def saving_of(c):
        m = sav_rx.search(c.get("highlight") or "")
        return int(m.group(1).replace(",", "")) if m else 0

    def pick(model, how):
        if how == "none":
            return None
        if how == "drop":
            pool = [c for c in drops if c["name"] not in used]
            names = set(c["name"] for c in cars_for(model))
            pool = [c for c in pool if c["name"] in names] or pool
            return pool[0] if pool else None
        pool = [c for c in cars_for(model) if c["name"] not in used] or cars_for(model)
        if not pool:
            return None
        if how == "saving":
            pool = sorted(pool, key=lambda c: (-saving_of(c), -len(c.get("highlight") or ""), c["price"]))
        else:
            pool = sorted(pool, key=lambda c: c["price"])
        return pool[0]

    def template_for(row):
        hint = " ".join([row.get("model", ""), row.get("hook", ""), row.get("story", "")])
        for t in T["types"]:
            m = t["match"]
            if re.fullmatch(m["type"], row.get("type", "") or "") and (not m.get("hint") or re.search(m["hint"], hint)):
                return t
        return T["types"][-1]

    def trend_line(model, t):
        for name in T["modelTags"].get(model, []) + t.get("trendTags", []):
            g = tags.get(name)
            if g:
                return W["trendLine"].format(tag=g["name"], views=money(g["views"]), ratio=g["ratio"], date=(trend or {}).get("dataDate", ""))
        return W["trendNone"]

    def examples(t):
        """Our own best clips of this content type in the last 60 days: the evidence that the formula's type works for us."""
        rx = t["match"]["type"]
        if rx == ".*":
            return []
        L = [c for c in clips if c.get("type") and re.fullmatch(rx, c["type"]) and c.get("status") != "new"]
        L.sort(key=lambda c: -c["x"])
        return [{"title": c["title"][:70], "views": c["views"], "x": c["x"], "comments": c["comments"], "link": c.get("link", ""), "handle": c["handle"]} for c in L[:2] if c["x"] >= 1.5]

    plan_plates = {}
    for row in plan.get("rows", []):
        for m in plate_rx.finditer(" ".join([row.get("story") or "", row.get("hook") or ""])):
            pl = re.sub(r"\s+", "", m.group(1))
            if pl in cars_db:
                plan_plates.setdefault(pl, []).append(row.get("shoot") or "")
    taken = set()

    def near(d1, d2):
        a, b = days_since(d1), days_since(d2)
        return a is not None and b is not None and abs(a - b) <= 7

    def replacement(model, shoot, exclude):
        """A ready-to-sell car of the same model, not grade D, not in the plan within a week: price-reduced first, then longest in stock."""
        if model not in mrow and model not in T["aliases"]:
            return None
        rx = re.compile(T["aliases"].get(model) or re.escape(model.lower()), re.I)
        pool = []
        for pl, c in cars_db.items():
            nm, grade = clean_name(c.get("name") or "")
            if c.get("stage") != "show" or c.get("status") == "sold" or grade == "D" or not rx.search(nm.lower()):
                continue
            if pl in exclude or pl in taken or any(near(shoot, d) for d in plan_plates.get(pl, [])):
                continue
            drop = (c["was"] - c["price"]) if c.get("was") and c.get("price") and c["was"] > c["price"] else 0
            pool.append((0 if drop else 1, -(days_since(c.get("dateIn") or "") or 0), pl))
        return sorted(pool)[0][2] if pool else None

    items = []
    for row in plan.get("rows", []):
        used = used_by.setdefault(row.get("shoot", ""), set())
        t = template_for(row)
        model = row.get("model") or ""
        real_model = model in mrow or model in T["aliases"]
        car = pick(model, t.get("pickCar", "saving"))
        if T.get("modelOnly"):
            car = None                      # the team picks the actual car in the Monday meeting; scripts carry the model only
        if car:
            used.add(car["name"])
        host = row.get("host") or ""
        fem = host in T["female"]
        sav = saving_of(car) if car else 0
        hl = norm((car or {}).get("highlight") or "")
        parts = short_name(car["name"]).split(" ") if car else []
        v = {"model": (parts[1] if car and not real_model and len(parts) > 1 else (model if real_model else "")) or W["modelSlot"], "host": host,
             "p": W["pf"] if fem else W["pm"], "q": W["qf"] if fem else W["qm"], "reply": host if fem and host else W["team"],
             "car": short_name(car["name"]) if car else W["noCar"].format(model=(model if real_model else "") or W["modelSlot"]), "carShort": short_name(car["name"]) if car else ((model if real_model else "") or W["modelSlot"]),
             "price": money(car["price"]) if car else W["priceSlot"], "saving": money(sav) if sav else W["savingSlot"],
             "old": money(car.get("old")) if car and car.get("old") else W["oldSlot"], "drop": money(car["old"] - car["price"]) if car and car.get("old") else W["dropSlot"],
             "highlightLine": (hl if len(hl) <= 90 else hl[:90].rsplit(" ", 1)[0]) if hl else W["highlightSlot"]}
        v["kw"] = v["model"]
        fill = lambda s: re.sub(r"\{(\w+)\}", lambda m: str(v.get(m.group(1), m.group(0))), s or "")
        handle = T["channels"].get(row.get("ch", ""), "")
        if t.get("pickCar") == "drop":
            us = W["usDrop"].format(n=len(drops), d0=((stock_prev or {}).get("readAt") or "")[:10], d1=((stock or {}).get("readAt") or "")[:10])
            if car:
                us += " " + W["usDropCar"].format(car=v["carShort"], old=v["old"], price=v["price"])
        elif model in mrow:
            m = mrow[model]
            us = W["usStock"].format(model=model, stock=int(m.get("stock") or 0), aged=int(m.get("aged") or 0), tiktok=int(m.get("tiktok") or 0), leads=int(m.get("leads") or 0))
        elif handle in chan:
            c = chan[handle]
            us = W["usChannel"].format(ch=row.get("ch", ""), baseline=money(c.get("baseline")), leads=(c.get("leadsNow") or 0) if not c.get("noLeadLabel") else 0)
        else:
            us = W["usNone"]
        rows_f = [{k: fill(r.get(k, "")) for k in ("t", "shot", "say", "text")} for r in t["rows"]]
        cta_row = next((r for r in rows_f if W["ctaWord"] in r["say"] or W["ctaWord"] in r["text"]), rows_f[-1])
        portal = {"hook": rows_f[0]["say"], "cta": cta_row["say"] if W["ctaWord"] in cta_row["say"] else cta_row["text"],
                  "story": "\n".join("[%s] %s%s" % (r["t"], r["say"], (" (" + W["onScreen"] + ": " + r["text"] + ")") if r["text"] else "") for r in rows_f)}
        items.append({"planId": row["id"], "portal": portal, "name": " · ".join(x for x in [row.get("type"), model] if x), "channel": row.get("ch", ""), "handle": handle,
                      "length": t["length"], "who": host, "status": row.get("status") or W["statusNone"], "shoot": row.get("shoot", ""), "formula": t["label"], "formulaKey": t["key"],
                      "teamHook": norm(row.get("hook")), "teamStory": norm(row.get("story")), "teamCta": norm(row.get("cta")),
                      "car": {"name": car["name"], "price": car["price"], "highlight": hl} if car else None, "carMissing": bool(real_model and not car and t.get("pickCar") != "none" and not T.get("modelOnly")),
                      "script": [{k: fill(r.get(k, "")) for k in ("t", "shot", "say", "text")} for r in t["rows"]], "caption": fill(t.get("caption", "")),
                      "circles": {"us": us, "comp": t.get("comp", ""), "trend": trend_line(model, t)}, "proof": t.get("proof", ""), "proofLevel": t.get("proofLevel", "own")})
        items[-1]["hooks"] = [{"say": fill(h["say"]), "proof": h.get("proof", "")} for h in t.get("hooks", [])]
        items[-1]["cta"] = portal["cta"]
        notes = []
        if row.get("ch") == T.get("saleChannel") and real_model and model not in T.get("marketModels", [model]):
            notes.append(W["notMarket"])
        if norm(row.get("story")):
            notes.append(W["storyHasPlates"])
        items[-1]["notes"] = notes
        per = []
        seen = set()
        row_plates = []
        for m in plate_rx.finditer(" ".join([row.get("story") or "", row.get("hook") or ""])):
            pl = re.sub(r"\s+", "", m.group(1))
            if pl in cars_db and pl not in row_plates:
                row_plates.append(pl)
        chosen, dropped = [], []
        for pl in row_plates:
            c0 = cars_db[pl]
            st0 = c0.get("stage") or ""
            upcoming = (row.get("shoot") or "") >= today      # past weeks are already shot: never change them
            if upcoming and (st0 in W["notSellable"] or c0.get("status") == "sold") and re.fullmatch(t["match"]["type"], "ขาย"):
                new = replacement(model, row.get("shoot") or "", set(row_plates) | set(x[0] for x in chosen))
                if new:
                    taken.add(new)
                    cn = cars_db[new]
                    why = W["swapDrop"] if (cn.get("was") and cn.get("price") and cn["was"] > cn["price"]) else W["swapOld"]
                    chosen.append((new, W["swapped"].format(old=pl, stage=W["stages"].get(st0, st0), why=why)))
                else:
                    dropped.append(W["noSwap"].format(stage=W["stages"].get(st0, st0), model=model) .replace("คันนี้", pl + " "))
            else:
                chosen.append((pl, ""))
        for pl, swap_note in chosen:
            c = cars_db.get(pl)
            if not c or pl in seen:
                continue
            seen.add(pl)
            nm, grade = clean_name(c.get("name") or "")
            nm = nm or norm("%s %s %s" % (c.get("brand", ""), c.get("model", ""), c.get("year") or ""))
            drop = (c["was"] - c["price"]) if c.get("was") and c.get("price") and c["was"] > c["price"] else 0
            vv = dict(v, car=nm, carShort=nm, price=money(c.get("price")) or W["priceSlot"], old=money(c.get("was")) or W["oldSlot"], drop=money(drop) or W["dropSlot"],
                      km=money(c.get("km")) or W["kmSlot"])
            f2 = lambda s, vv=vv: re.sub(r"\{(\w+)\}", lambda mm: str(vv.get(mm.group(1), mm.group(0))), s or "").replace(W["kmSlot"], vv["km"])
            pr = c.get("price") or 0
            vv["budget"] = money((pr // 50000 + 1) * 50000) if pr else W["priceSlot"]
            plain = [W["hookDefault"], W["hookBudget"]] if pr else [W["hookDefault"]]
            hk = f2(W["hookDrop"] if drop else (W["hookLowKm"] if c.get("km") and c["km"] <= 60000 else plain[len(per) % len(plain)]))
            rows_c = [{k: f2(r.get(k, "")) for k in ("t", "shot", "say", "text")} for r in t["rows"]]
            if rows_c:
                rows_c[0]["say"] = hk
            stage = c.get("stage") or ""
            warn = []
            if (row.get("shoot") or "") >= today and (stage in W["notSellable"] or c.get("status") == "sold"):
                warn.append(W["carNotForSale"].format(stage=W["stages"].get(stage, stage)))
            if grade == "D" and (row.get("shoot") or "") >= today:
                warn.append(W["carGradeD"])
            per.append({"plate": pl, "name": nm, "grade": grade, "year": c.get("year"), "color": c.get("color", ""), "km": c.get("km"), "price": c.get("price"), "was": c.get("was") if drop else None,
                        "drop": drop, "days": days_since(c.get("dateIn") or ""), "stage": W["stages"].get(stage, stage), "warn": warn, "swap": swap_note, "hook": hk, "script": rows_c,
                        "caption": f2(t.get("caption", ""))})
            if len(per) >= 6:
                break
        items[-1]["cars"] = per
        items[-1]["notes"] = items[-1].get("notes", []) + dropped
        fb = next((x for x in T["types"] if x["key"] == t.get("fallback")), None)
        if fb and t.get("proofLevel", "own") != "own":
            rows2 = [{k: fill(r.get(k, "")) for k in ("t", "shot", "say", "text")} for r in fb["rows"]]
            cta2 = next((r for r in rows2 if W["ctaWord"] in r["say"] or W["ctaWord"] in r["text"]), rows2[-1])
            items[-1]["alt"] = {"formula": fb["label"], "length": fb["length"], "script": rows2, "caption": fill(fb.get("caption", "")), "proof": fb.get("proof", ""),
                                "portal": {"hook": rows2[0]["say"], "cta": cta2["say"] if W["ctaWord"] in cta2["say"] else cta2["text"],
                                           "story": "\n".join("[%s] %s%s" % (r["t"], r["say"], (" (" + W["onScreen"] + ": " + r["text"] + ")") if r["text"] else "") for r in rows2)}}

    slot = lambda s: re.sub(r"\{(\w+)\}", lambda m: ("[" + W["slots"][m.group(1)] + "]") if W["slots"].get(m.group(1)) else "", s or "")
    formulas = [{"key": t["key"], "name": t["label"], "length": t["length"], "types": t["match"]["type"].replace("|", ", ").replace(".*", W["anyType"]),
                 "proof": t.get("proof", ""), "proofLevel": t.get("proofLevel", "own"), "examples": examples(t), "comp": t.get("comp", ""),
                 "script": [{k: slot(r.get(k, "")) for k in ("t", "shot", "say", "text")} for r in t["rows"]], "caption": slot(t.get("caption", ""))} for t in T["types"]]
    return {"start": plan.get("start", ""), "end": plan.get("end", ""), "today": plan.get("today", ""), "carsAt": (own or {}).get("carsAt", ""), "carCount": len(cars_db), "items": items, "formulas": formulas, "drops": len(drops)}

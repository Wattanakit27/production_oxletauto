# -*- coding: utf-8 -*-
"""The Monitor stock sheet ("รถในสต็อก ปี"), read from a saved copy of its values.

This server cannot open Google Sheets by itself. A copy of the range 'รถในสต็อก ปี'!A1:AC400 is saved as JSON
({"values": [[...]]}) by whoever has the Sheets connection, and this module turns it into car records.
The sheet itself is never written.
"""
import json
import re
from pathlib import Path

COLS = {"code": 0, "model": 1, "status": 2, "year": 3, "plate": 4, "age": 6, "price_first": 8, "price": 9, "advice": 14,
        "repair_days": 15, "ready_days": 16, "booked": 17, "lead_year": 21, "todo": 27, "why": 28}


def num(v):
    v = re.sub(r"[^\d.-]", "", str(v or ""))
    try:
        return int(float(v)) if v not in ("", "-", ".") else None
    except ValueError:
        return None


def load(path):
    """Returns (title_line, cars). A car row is one whose first cell is a stock code like CS02966."""
    vals = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    vals = vals["values"] if isinstance(vals, dict) else vals
    title = (vals[0][0] if vals and vals[0] else "").strip()
    cars = []
    for r in vals:
        if not r or not re.match(r"^CS\d+", str(r[0]).strip(), re.I):
            continue
        g = lambda k: (str(r[COLS[k]]).strip() if COLS[k] < len(r) else "")
        plate_raw = g("plate")
        plate = "".join(re.sub(r"\(.*?\)", "", plate_raw).split())
        advice = g("advice")
        cars.append({"code": g("code"), "model": g("model"), "status": g("status"), "year": num(g("year")), "plate": plate, "plateRaw": plate_raw,
                     "age": num(g("age")), "price": num(g("price")), "priceFirst": num(g("price_first")), "red": advice.startswith("🔴"),
                     "advice": advice, "booked": num(g("booked")) or 0, "leadYear": num(g("lead_year")) or 0, "todo": g("todo"), "why": g("why")})
    return title, cars

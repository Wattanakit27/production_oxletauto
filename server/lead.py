# -*- coding: utf-8 -*-
"""Lead numbers for the Dashboard, read from the company database (read-only).

Python port of db-bridge/pull-lead.js + lead-pull/build.js. Same rule as before:
  - rows of dash_lead_sheet_row counted on received_date, whatever tab they sit in
  - lead_type containing RJ is not counted
  - a lead copied into several tabs (same code + phone + date) is counted once
  - channel matched after removing spaces and lowercasing (channel-map.json)
  - the Inbox columns are not in the database: kept as already stored
  - licence-plate leads (SP numbers) come from the sheet tab "ป้ายทะเบียน", which SaleForce fills from the plate group and
    copies into the same table (tab = that name, since 2026-12-09); only the ones whose channel is the TikTok plate channel
    are counted (column 11), the tab's other channels (FB page, LINE@ ...) are not TikTok leads
The connection settings are read from the .env file (PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD); this
module never prints them.
"""
import datetime
import json
import math
import os
import re
import ssl
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV_FILE = Path(os.environ.get("OXLET_PG_ENV", HERE.parent / "db-bridge" / ".env"))
MAP_FILE = Path(os.environ.get("OXLET_CHANNEL_MAP", HERE.parent / "db-bridge" / "channel-map.json"))
BKK = datetime.timezone(datetime.timedelta(hours=7))

COL = {"guru": 2, "boss": 5, "main": 8, "plate": 11, "sand": 14, "l888": 17, "newcar": 20,
       "live_boss": 22, "live_main": 23, "live_guru": 24, "live_888": 25, "ads": 26, "first": 32}
# the 8th channel (added 2026-12-04) sits after the old 31 columns: 31 Inbox, 32 Lead, 33 %; older months simply lack them
W = 34
IN = [1, 4, 7, 10, 13, 16, 19, 31]
LD = [2, 5, 8, 11, 14, 17, 20, 32]
LV = [22, 23, 24, 25, 26]
SUM = IN + LD + LV + [27, 28, 30]
DATE_RE = re.compile(r"^\d\d/\d\d/\d{4}$")
PLATE_TAB = "ป้ายทะเบียน"


def num(v):
    try:
        n = float(str("" if v is None else v).replace(",", ""))
        return n if math.isfinite(n) else 0
    except ValueError:
        return 0


def jsround(x):
    return int(math.floor(x + 0.5))


def fmt(n):
    return str(int(n)) if float(n).is_integer() else str(n)


def read_env():
    env = {}
    for line in ENV_FILE.read_text(encoding="utf8").splitlines():
        m = re.match(r"^\s*([A-Z_]+)\s*=\s*(.*?)\s*$", line)
        if m and not line.strip().startswith("#"):
            env[m.group(1)] = m.group(2)
    return env


def query_counts(ym):
    """Returns (rows [(date_text, channel_key, from_plate_tab, n)], total_rows, minutes_since_last_sync)."""
    import pg8000.native
    env = read_env()
    if not env.get("PGPASSWORD"):
        raise RuntimeError("PGPASSWORD is empty in " + ENV_FILE.name)
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE                       # same as before: encrypted, certificate not checked
    con = pg8000.native.Connection(user=env.get("PGUSER"), password=env["PGPASSWORD"], host=env.get("PGHOST"),
                                   port=int(env.get("PGPORT") or 5432), database=env.get("PGDATABASE"),
                                   ssl_context=ctx, timeout=30)
    try:
        con.run("SET default_transaction_read_only = on")
        con.run("SET statement_timeout = 30000")
        first = ym + "-01"
        rows = con.run(
            "with r as (select tab, tab_month, received_date, channel, lead_type, "
            "first_value(tab_month) over (partition by code, phone, received_date "
            "order by (tab_month = cast(:d as date)) desc, tab_month desc) pref "
            "from dash_lead_sheet_row where received_date >= cast(:d as date) "
            "and received_date < (cast(:d as date) + interval '1 month')) "
            "select cast(received_date as text) d, lower(replace(channel,' ','')) k, (tab = :p) p, cast(count(*) as int) n "
            "from r where tab_month = pref and lead_type not like '%RJ%' group by 1, 2, 3", d=first, p=PLATE_TAB)
        meta = con.run(
            "select cast(count(*) as int) n, max(synced_at) s from dash_lead_sheet_row "
            "where received_date >= cast(:d as date) and received_date < (cast(:d as date) + interval '1 month')", d=first)
    finally:
        con.close()
    total, synced = meta[0]
    age = None
    if synced is not None:
        if synced.tzinfo is None:
            synced = synced.replace(tzinfo=datetime.timezone.utc)
        age = round((datetime.datetime.now(datetime.timezone.utc) - synced).total_seconds() / 60)
    return rows, total, age


def count_rows(rows, cmap):
    """Database rows -> ({day: {channel: n}}, rows of channels not in the map).
    A row of the licence-plate tab counts only for the plate channel (its other channels are not TikTok leads)."""
    counts, unmatched = {}, 0
    for d, k, p, n in rows:
        b = cmap.get(k)
        if p and b != "plate":
            continue
        if not b:
            unmatched += n
            continue
        o = counts.setdefault(int(str(d)[8:10]), {})
        o[b] = o.get(b, 0) + n
    return counts, unmatched


IG_RE = re.compile(r"^ig|instagram|ไอจี")


def ig_counts(rows):
    """Instagram leads, kept apart from the TikTok table: {iso day: {channel: n}} (channel = the sheet's text without spaces)."""
    out = {}
    for d, k, p, n in rows:
        if k and IG_RE.search(k):
            o = out.setdefault(str(d)[:10], {})
            o[k] = o.get(k, 0) + n
    return out


def build_rows(counts, prev, today):
    """The month table in the shape the page reads (34 columns, one row per day, blank row, total row)."""
    y, m, dd = today.year, today.month, today.day
    dim = (datetime.date(y + (m == 12), m % 12 + 1, 1) - datetime.timedelta(days=1)).day
    dmy = lambda d: "%02d/%02d/%04d" % (d, m, y)
    prev_row = {r[0]: r for r in (prev.get("rep") or []) if r and DATE_RE.match(str(r[0] or ""))}
    rep, tot = [], [0] * W
    for d in range(1, dim + 1):
        key = dmy(d)
        p = prev_row.get(key, [])
        if d > dd:
            rep.append([key])
            continue
        keep = lambda i: (str(p[i]).strip() if i < len(p) and re.match(r"^\d+$", str("" if p[i] is None else p[i]).strip()) else "")
        r = [""] * W
        r[0] = key
        for i in IN:
            r[i] = keep(i)
        for b, c in COL.items():
            r[c] = str(counts.get(d, {}).get(b, 0))
        for j, ic in enumerate(IN):
            r[ic + 2] = ("%d%%" % jsround(num(r[LD[j]]) / num(r[ic]) * 100)) if r[ic] != "" and num(r[ic]) > 0 else ""
        has_in = any(r[i] != "" for i in IN)
        in_sum = sum(num(r[i]) for i in IN)
        ld = sum(num(r[i]) for i in LD)
        lv = sum(num(r[i]) for i in LV)
        r[27] = fmt(in_sum) if has_in else ""
        r[28] = fmt(ld)
        r[29] = ("%d%%" % jsround(ld / in_sum * 100)) if has_in and in_sum > 0 else ""
        r[30] = fmt(ld + lv)
        for i in SUM:
            tot[i] += num(r[i])
        rep.append(r)
    t = [""] * W
    t[0] = "รวมทั้งเดือน"
    for i in SUM:
        t[i] = fmt(tot[i])
    for j, ic in enumerate(IN):
        t[ic + 2] = ("%d%%" % jsround(tot[LD[j]] / tot[ic] * 100)) if tot[ic] > 0 else ""
    t[29] = ("%d%%" % jsround(tot[28] / tot[27] * 100)) if tot[27] > 0 else ""
    rep.append([])
    rep.append(t)
    return rep, tot


def check(rep, today):
    """The same sanity checks build.js made before anything is stored. Returns an error text or ''."""
    days = [r for r in rep if r and DATE_RE.match(str(r[0]))]
    total = next((r for r in rep if r and r[0] and not DATE_RE.match(str(r[0]))), None)
    if not days or not total:
        return "month table is incomplete"
    for r in rep:
        if any(not isinstance(c, str) for c in r):
            return "every cell must be text"
    for c in SUM:
        s = sum(num(r[c]) if c < len(r) else 0 for r in days)
        if s != num(total[c]):
            return "column %d adds up to %s but the total row says %s" % (c, s, num(total[c]))
    for r in days:
        if len(r) < 31:
            continue
        ld = sum(num(r[c]) for c in LD)
        lv = sum(num(r[c]) for c in LV)
        if num(r[28]) != ld or num(r[30]) != ld + lv:
            return "%s does not add up" % r[0]
    return ""


def pull(get_doc, set_doc, today=None):
    """Runs one pull. Returns a one-line result starting with OK, SKIP or ERROR."""
    today = today or datetime.datetime.now(BKK).date()
    ym = "%04d-%02d" % (today.year, today.month)
    cur = get_doc("cache", "lead")
    try:
        prev = json.loads(cur["data"]) if cur and isinstance(cur.get("data"), str) else None
    except ValueError:
        prev = None
    if not prev or not isinstance(prev.get("set"), list) or len(prev["set"]) < 7:
        return "ERROR the stored Lead document has no settings rows (import the data first: python manage.py import <folder>)"
    cmap = json.loads(MAP_FILE.read_text(encoding="utf8"))
    rows, total_rows, age = query_counts(ym)
    if total_rows > 0 and age is not None and age > 180:
        return "ERROR the database copy of the lead sheet is %d minutes old (its own sync looks stopped)" % age
    counts, unmatched = count_rows(rows, cmap)
    ig = ig_counts(rows)                                  # IG leads go to their own document, shown as a separate block
    set_doc("leadig", ym, {"days": ig, "at": int(time.time() * 1000)})
    rep, tot = build_rows(counts, prev, today)
    bad = check(rep, today)
    if bad:
        return "ERROR " + bad
    # never replace a month that has numbers with zeros
    p_days = [r for r in (prev.get("rep") or []) if r and DATE_RE.match(str(r[0] or ""))]
    p_tot = next((r for r in (prev.get("rep") or []) if r and r[0] and not DATE_RE.match(str(r[0]))), None)
    p_all = num(p_tot[30]) if p_tot and len(p_tot) > 30 else 0
    same_month = bool(p_days) and p_days[0][0][3:] == "%02d/%04d" % (today.month, today.year)
    if same_month and p_all > 0 and tot[30] == 0:
        return "SKIP this month's leads read as 0 but %s are stored; not overwriting" % fmt(p_all)
    doc = {"data": json.dumps({"rep": rep, "set": prev["set"]}, ensure_ascii=False, separators=(",", ":")),
           "at": int(time.time() * 1000), "by": "auto-task", "src": "db"}
    set_doc("cache", "lead", doc)
    set_doc("leadmonths", ym, doc)
    return "OK %s lead_all=%s lead_chat=%s live+ads=%s | database rows this month %s, synced %s | other channels not counted: %s" % (
        ym, fmt(tot[30]), fmt(tot[28]), fmt(tot[30] - tot[28]), total_rows,
        "never" if age is None else "%d min ago" % age, unmatched)

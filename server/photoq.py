"""รถรอถ่ายรูป: cars in stock that still have no backdrop photos on autosoft.

The company database keeps autosoft's photo count per car (cars_car.extra.image_count). A new car comes in with one
phone snapshot; after the backdrop shoot it has 10-20 photos. So a car with few photos still waits for its shoot, and
it drops off this list by itself once its photos are up. Read-only; stored in cache/photoq for the web page.
"""
import datetime
import json
import time

PHOTO_MIN = 4                     # a car with fewer photos than this still waits for its backdrop shoot
SKIP_STAGES = ("sold", "closing", "release")       # gone, or being handed over to the buyer


def rows_to_cars(rows):
    """rows: (code, plate, name, stage, branch, image_count, date_in, image_urls). Real cars only (autosoft names
    them "(A)".."(D)"; plate-for-sale rows are named ทะเบียนเทพ and skipped)."""
    out = []
    for code, plate, name, stage, branch, n, date_in, urls in rows:
        name = (name or "").strip()
        if not name.startswith("(") or stage in SKIP_STAGES or (n or 0) >= PHOTO_MIN:
            continue
        if isinstance(urls, str):
            try:
                urls = json.loads(urls)
            except ValueError:
                urls = None
        thumb = ""
        if isinstance(urls, list) and urls and isinstance(urls[0], dict):
            t = str(urls[0].get("thumb") or "")
            thumb = t if t.startswith("https://www.autosoftware.co.th/") else ""
        out.append({"code": str(code or ""), "plate": str(plate or ""), "name": name[:120], "stage": str(stage or ""),
                    "branch": str(branch or "")[:40], "n": int(n or 0), "in": str(date_in or "")[:10], "thumb": thumb})
    out.sort(key=lambda c: (c["in"], c["code"]), reverse=True)
    return out


def pull(set_doc):
    import lead
    con = lead.pg()
    try:
        rows = con.run(
            "select code, plate, extra->>'name', stage, branch, cast(extra->>'image_count' as int), "
            "cast(cast(date_in as date) as text), extra->'image_urls' from cars_car where deleted_at is null")
    finally:
        con.close()
    cars = rows_to_cars(rows)
    set_doc("cache", "photoq", {"cars": cars, "at": int(time.time() * 1000)})
    return "OK %d cars wait for photos" % len(cars)

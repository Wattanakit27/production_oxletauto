"""รถรอถ่ายรูป: cars in stock that still have no backdrop photos on autosoft.

The company database keeps autosoft's photo count per car (cars_car.extra.image_count). A new car comes in with one
phone snapshot; after the backdrop shoot it has 10-20 photos. So a car with few photos still waits for its shoot, and
it drops off this list by itself once its photos are up. Read-only; stored in cache/photoq for the web page.
"""
import datetime
import json
import re
import time
from pathlib import Path

PHOTO_BASE = "https://www.autosoftware.co.th/oxletauto/resource/cars/thumbs/"   # same as config/photos (manage.py)
PHOTO_RE = re.compile(r"^[0-9a-f]{32}\.(jpe?g|png|webp)$", re.I)
PLANS_FILE = Path(__file__).resolve().parent.parent / "plans" / "photoq.json"   # the PC's autosoft check comes in here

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
        if isinstance(urls, str) and urls.startswith("https://"):
            urls = [{"thumb": urls}]                        # oxletcal_photo_queue() gives the thumbnail url itself
        elif isinstance(urls, str):
            try:
                urls = json.loads(urls)
            except ValueError:
                urls = None
        thumb = ""
        if isinstance(urls, list) and urls and isinstance(urls[0], dict):
            t = str(urls[0].get("thumb") or "")
            thumb = t if t.startswith("https://www.autosoftware.co.th/") else ""
        out.append({"code": str(code or ""), "plate": str(plate or ""), "name": name[:120], "stage": str(stage or ""),
                    "branch": str(branch or "")[:40], "n": int(n or 0), "in": _day(date_in), "thumb": thumb})
    out.sort(key=lambda c: (c["in"], c["code"]), reverse=True)
    return out


def _day(v):
    """A date as YYYY-MM-DD: a date, an ISO text, or d/m/yyyy (Buddhist year allowed)."""
    if isinstance(v, (datetime.date, datetime.datetime)):
        return v.isoformat()[:10]
    t = str(v or "").strip()
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})", t)
    if m:
        y = int(m.group(3))
        return "%04d-%02d-%02d" % (y - 543 if y > 2400 else y, int(m.group(2)), int(m.group(1)))
    return t[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", t) else ""


def query_server():
    """On the production server: the read-only function SaleForce made for this (17 Dec 2026). Its account may not
    read cars_car itself."""
    import lead
    con = lead.pg()
    try:
        rows = con.run("select code, plate, name, stage, branch, image_count, date_in, thumb from public.oxletcal_photo_queue()")
    finally:
        con.close()
    return rows_to_cars(rows)


def query():
    import lead
    con = lead.pg()
    try:
        rows = con.run(
            "select code, plate, extra->>'name', stage, branch, cast(extra->>'image_count' as int), "
            "cast(cast(date_in as date) as text), extra->'image_urls' from cars_car where deleted_at is null")
    finally:
        con.close()
    return rows_to_cars(rows)


SNAP_DAYS = 3                     # an autosoft check (photo counts read while the user is logged in) counts for 3 days


def apply_autosoft(cars, snap, now_ms=None):
    """The company database copies autosoft only about once a night. A fresher check read from autosoft itself
    (snap = {"at", "n": {plate: photos}, "stock": [plates in autosoft's stock list], "extra": [cars not yet in the
    database]}) wins while it is under SNAP_DAYS old: cars whose photos are up or that left the stock drop off,
    and new cars the database has not seen yet are added."""
    now_ms = now_ms or int(time.time() * 1000)
    if not isinstance(snap, dict) or now_ms - int(snap.get("at") or 0) > SNAP_DAYS * 864e5:
        return cars
    n, stock = snap.get("n") or {}, set(snap.get("stock") or [])
    out = [c for c in cars if (not stock or c["plate"] in stock) and int(n.get(c["plate"], c["n"])) < PHOTO_MIN]
    for c in out:
        if c["plate"] in n:
            c["n"] = int(n[c["plate"]])
    have = {c["plate"] for c in out} | {c["plate"] for c in cars}
    out += [dict(x) for x in snap.get("extra") or [] if isinstance(x, dict) and x.get("plate") not in have and int(x.get("n") or 0) < PHOTO_MIN]
    out.sort(key=lambda c: (c["in"], c["code"]), reverse=True)
    return out


def read_snap(path=None):
    try:
        return json.loads(Path(path or PLANS_FILE).read_text(encoding="utf-8-sig")).get("autosoft")
    except (OSError, ValueError, AttributeError):
        return None


def add_photos(cars, get_doc, set_doc):
    """New cars get a photo on the calendar (config/photos) without waiting for a car-photos.json refresh.
    Only plates with no photo yet, or whose photo came from here before ("auto"): a photo from the file is never
    replaced. Returns how many changed."""
    cur = get_doc("config", "photos") or {}
    photos = dict(cur.get("photos") or {}) if cur.get("base", PHOTO_BASE) == PHOTO_BASE else {}
    auto = set(cur.get("auto") or [])
    branch = dict(cur.get("branch") or {})
    n = 0
    for c in cars:
        plate, t = "".join(str(c.get("plate") or "").split())[:12], str(c.get("thumb") or "")
        b = str(c.get("branch") or "")
        if plate and b in ("BK", "ON") and branch.get(plate) != b:   # queue cars keep their branch fresh (30-min pull)
            branch[plate] = b
            n += 1
        f = t[len(PHOTO_BASE):] if t.startswith(PHOTO_BASE) else ""
        if not plate or not PHOTO_RE.match(f) or (plate in photos and plate not in auto) or photos.get(plate) == f:
            continue
        photos[plate] = f
        auto.add(plate)
        n += 1
    if n:
        set_doc("config", "photos", dict(cur, base=PHOTO_BASE, photos=photos, auto=sorted(auto), branch=branch))
    return n


def pull(set_doc, path=None, get_doc=None):
    """Server job (every 30 min): the database list, with the latest autosoft check (plans/photoq.json) on top."""
    cars = apply_autosoft(query_server(), read_snap(path))
    set_doc("cache", "photoq", {"cars": cars, "at": int(time.time() * 1000), "src": "db"})
    n = add_photos(cars, get_doc, set_doc) if get_doc else 0
    return "OK %d cars wait for photos" % len(cars) + (" · %d new car photos" % n if n else "")


def clean_file(j):
    """plans/photoq.json pushed by the office PC -> the cache document, checked like any other upload."""
    cars = j.get("cars") if isinstance(j, dict) else None
    if not isinstance(cars, list) or len(cars) > 500:
        raise ValueError("bad photo queue")
    out = []
    for c in cars:
        if not isinstance(c, dict):
            raise ValueError("bad photo queue row")
        row = {k: str(c.get(k) or "")[:n] for k, n in (("code", 20), ("plate", 20), ("name", 120), ("stage", 20), ("branch", 10), ("in", 10), ("thumb", 200))}
        if not row["code"] or (row["thumb"] and not row["thumb"].startswith("https://www.autosoftware.co.th/")):
            raise ValueError("bad photo queue row")
        row["n"] = int(c.get("n") or 0) if str(c.get("n") or 0).isdigit() else 0
        out.append(row)
    return {"cars": out, "at": int(j.get("at") or 0) if str(j.get("at") or 0).isdigit() else 0, "src": "pc"}


def push(repo):
    """Run on the office PC (Task Scheduler, 09:00 and 16:00): read the stock, write plans/photoq.json in a clone of the
    repository and push it only when the list changed. The server imports plans/ within a minute, without a restart."""
    import subprocess
    from pathlib import Path
    root = Path(repo)
    git = lambda *a: subprocess.run(["git", "-C", str(root)] + list(a), check=True, capture_output=True, text=True).stdout
    git("reset", "-q")                                  # a run that stopped halfway may have left the file staged
    git("checkout", "-q", "--", "plans")
    git("pull", "-q", "--rebase")
    f = root / "plans" / "photoq.json"
    old, snap = None, None
    if f.exists():
        try:
            prev = json.loads(f.read_text(encoding="utf-8"))
            old, snap = prev.get("cars"), prev.get("autosoft")
        except ValueError:
            pass
    cars = apply_autosoft(query(), snap)
    if old == cars:
        return "SAME %d cars, nothing pushed" % len(cars)
    body = {"cars": cars, "at": int(time.time() * 1000)}
    if snap and int(snap.get("at") or 0) > time.time() * 1000 - SNAP_DAYS * 864e5:
        body["autosoft"] = snap
    f.write_text(json.dumps(body, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    git("add", "plans/photoq.json")
    git("commit", "-q", "-m", "รถรอถ่ายรูป: %d คัน (อัปเดตอัตโนมัติจากคอมสำนักงาน)\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" % len(cars))
    git("push", "-q")
    return "PUSHED %d cars" % len(cars)


if __name__ == "__main__":
    import sys
    if len(sys.argv) == 3 and sys.argv[1] == "push":
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
        try:
            msg = push(sys.argv[2])
        except Exception as e:
            msg = "ERROR %s: %s" % (type(e).__name__, str(e)[:300])
        print(stamp, msg)
    else:
        print("usage: python photoq.py push <clone of the repository>")

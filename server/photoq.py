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


def pull(set_doc):
    """On a server whose database account may read cars_car (not the production one: there this PC pushes the list)."""
    cars = query()
    set_doc("cache", "photoq", {"cars": cars, "at": int(time.time() * 1000), "src": "db"})
    return "OK %d cars wait for photos" % len(cars)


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
    cars = query()
    f = root / "plans" / "photoq.json"
    old = None
    if f.exists():
        try:
            old = json.loads(f.read_text(encoding="utf-8")).get("cars")
        except ValueError:
            pass
    if old == cars:
        return "SAME %d cars, nothing pushed" % len(cars)
    f.write_text(json.dumps({"cars": cars, "at": int(time.time() * 1000)}, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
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

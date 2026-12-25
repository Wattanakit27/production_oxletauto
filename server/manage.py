# -*- coding: utf-8 -*-
"""Admin commands for the Oxlet Content Calendar server.

  python manage.py adduser <name> <viewer|editor|admin>   add a person or change their role/password (asks for the password)
  python manage.py deluser <name>
  python manage.py users
  python manage.py import <folder>      load documents exported from the Claude page: <folder>/<collection>/<id>.json
  python manage.py export <file.json>   write every document to one JSON file
  python manage.py pull-lead            read this month's leads from the company database now
  python manage.py backup               write today's database copy to data/backups
  python manage.py import-plans <dir>   put the plan files of the repository's plans/ folder on the calendar (each file
                                        once per content; rows the team touched are left alone). Used by auto-deploy.
  python manage.py pull-plan [date]     refresh the clips from the portal's plan table (read-only there); overwrites
                                        the plan fields of clips here with the portal's, adds rows that are new.
                                        Takes rows shot/posted on or after the date (default: 1st of this month)
"""
import getpass
import json
import re
import sys
from pathlib import Path

from werkzeug.security import generate_password_hash

import app


def adduser(name, role):
    if role not in app.ROLES:
        raise SystemExit("role must be one of: " + ", ".join(app.ROLES))
    if not name.strip() or len(name) > 40:
        raise SystemExit("name is empty or too long")
    pw = getpass.getpass("Password for %s: " % name)
    if len(pw) < 6:
        raise SystemExit("password must be at least 6 characters")
    if pw != getpass.getpass("Again: "):
        raise SystemExit("the two passwords are different")
    with app.connect() as c:
        c.execute("insert into users(name, role, pwhash) values(?, ?, ?) on conflict(name) do update set role = excluded.role, pwhash = excluded.pwhash",
                  (name, role, generate_password_hash(pw)))
    print("saved: %s (%s)" % (name, role))


def deluser(name):
    with app.connect() as c:
        n = c.execute("delete from users where name = ?", (name,)).rowcount
    print("removed" if n else "no such user")


def import_folder(folder):
    root = Path(folder)
    if not root.is_dir():
        raise SystemExit("not a folder: " + folder)
    count, skipped = {}, []
    for f in sorted(root.glob("*/*.json")):
        col, doc_id = f.parent.name, f.stem
        if not app.COL_RE.match(col) or not app.ID_RE.match(doc_id):
            skipped.append(str(f)); continue
        try:
            j = json.loads(f.read_text(encoding="utf-8-sig"))
        except ValueError:
            skipped.append(str(f)); continue
        # an export file is either the document itself or {"id":..., "data":{...}, "version":...}
        if isinstance(j, dict) and isinstance(j.get("data"), dict) and set(j) <= {"id", "data", "version", "updatedAt", "createdAt"}:
            j = j["data"]
        if not isinstance(j, dict):
            skipped.append(str(f)); continue
        app.set_doc(col, doc_id, j)
        count[col] = count.get(col, 0) + 1
    for col in sorted(count):
        print("%-12s %d" % (col, count[col]))
    print("imported %d documents" % sum(count.values()))
    if skipped:
        print("skipped %d files that were not readable documents:" % len(skipped))
        for s in skipped[:20]:
            print("  " + s)


PLAN_FIELDS = ("date", "shoot", "ch", "type", "model", "plate", "hook", "story", "cta", "host", "owner", "note", "status", "shot", "week", "count")


def pull_plan(since=None):
    """One-way refresh from dash_content_clip (the portal's Calendar). A portal row belongs to the clip whose id is
    in its src column; rows without one are added as p<id>. Nothing is written to the portal.
    Only rows shot or posted on/after `since` are taken (default: the 1st of this month), because the months before
    were cleared from this web on 1 Dec 2026 to start fresh."""
    import datetime
    import plan_week
    since = since or datetime.datetime.now(plan_week.BKK).date().replace(day=1).isoformat()
    datetime.date.fromisoformat(since)
    con = plan_week.connect()
    try:
        rows = con.run("select id, coalesce(src, ''), cast(date as text), cast(shoot as text), ch, type, model, plate, hook, story, cta, "
                       "host, owner, note, status, shot, week, count from dash_content_clip "
                       "where greatest(coalesce(shoot, date), coalesce(date, shoot)) >= cast(:d as date) order by id", d=since)
    finally:
        con.close()
    print("taking portal rows shot or posted on/after " + since)
    have = {d["id"]: d["data"] for d in app.list_col("clips")[0]}
    added = changed = same = 0
    for r in rows:
        doc_id = r[1] if r[1] and app.ID_RE.match(r[1]) else "p%d" % r[0]
        new = {k: ("" if v is None and k not in ("shot", "week", "count") else v) for k, v in zip(PLAN_FIELDS, r[2:])}
        new["shot"] = bool(new["shot"])
        cur = have.get(doc_id)
        if cur is None:
            app.set_doc("clips", doc_id, dict(new, portalId=r[0], posts={}, createdAt=0, updatedAt=0))
            added += 1
        elif any(cur.get(k) != new[k] for k in PLAN_FIELDS if not (new[k] in ("", None) and cur.get(k) in ("", None))) or cur.get("portalId") != r[0]:
            app.set_doc("clips", doc_id, dict(new, portalId=r[0]), merge=True)
            changed += 1
        else:
            same += 1
    print("portal rows %d: added %d, updated %d, already the same %d" % (len(rows), added, changed, same))


PHOTO_BASE = "https://www.autosoftware.co.th/oxletauto/resource/cars/thumbs/"   # car photo thumbnails (public files), keyed by plate
PHOTO_RE = re.compile(r"^[0-9a-f]{32}\.(jpe?g|png|webp)$", re.I)


def import_plans(folder):
    """plans/plan-*.json = planned sale-channel rows; plans/month-*.json = the month plan of every channel (shoot dates);
    plans/weekly.json = the weekly topic guide.
    A file is applied once per content (remembered in the database). The weekly guide is replaced only while it is
    still the one that came from a file: once an admin edits it on the web, the web's version is kept."""
    import datetime
    import hashlib
    import plan_rows
    import plan_week
    root = Path(folder)
    with app.connect() as c:
        seen = {r[0]: r[1] for r in c.execute("select k, v from meta where k like 'plans:%'")}

    def mark(name, sha):
        with app.connect() as c:
            c.execute("insert into meta(k, v) values(?, ?) on conflict(k) do update set v = excluded.v", ("plans:" + name, sha))

    today = datetime.datetime.now(plan_week.BKK).date().isoformat()
    channels = (app.get_doc("config", "main") or {}).get("channels") or []
    done = 0
    for f in sorted(root.glob("plan-*.json")) + sorted(root.glob("month-*.json")) + [x for x in [root / "weekly.json", root / "car-photos.json", root / "photoq.json", root / "stories.json", root / "shootlist.json"] if x.exists()]:
        raw = f.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        if seen.get("plans:" + f.name) == sha:
            continue
        try:
            j = json.loads(raw.decode("utf-8-sig"))
            if f.name == "photoq.json":
                import photoq
                doc = photoq.clean_file(j)                 # checked first, so a bad file is refused either way
                try:                                       # a new autosoft check: rebuild from the database with it on top
                    print("photoq.json: " + photoq.pull(app.set_doc, f, app.get_doc))
                except Exception as e:                     # database not reachable: the file's own list
                    app.set_doc("cache", "photoq", doc)
                    print("photoq.json: %d cars wait for photos (database not read: %s)" % (len(doc["cars"]), type(e).__name__))
            elif f.name == "stories.json":
                doc = plan_rows.clean_stories(j)
                app.set_doc("config", "stories", doc)
                print("stories.json: %d story cars" % len(doc["cars"]))
            elif f.name == "shootlist.json":
                doc = plan_rows.clean_shootlist(j)
                app.set_doc("config", "shootlist", doc)
                print("shootlist.json: %d cars to film" % len(doc["cars"]))
            elif f.name == "car-photos.json":
                photos = j.get("photos") if isinstance(j, dict) else None
                if not isinstance(photos, dict) or j.get("base") != PHOTO_BASE:
                    raise ValueError("bad car photos")
                photos = {str(k)[:12]: str(v) for k, v in photos.items() if PHOTO_RE.match(str(v))}
                cur = app.get_doc("config", "photos") or {}    # keep new-car photos the server job added (photoq.add_photos) unless the file has the plate
                auto = sorted(k for k in cur.get("auto") or [] if k not in photos and PHOTO_RE.match(str((cur.get("photos") or {}).get(k, ""))))
                photos.update({k: cur["photos"][k] for k in auto})
                branch = {k: v for k, v in (cur.get("branch") or {}).items() if v in ("BK", "ON")}   # branch per plate; the file wins
                branch.update({str(k)[:12]: v for k, v in (j.get("branch") or {}).items() if v in ("BK", "ON")})
                app.set_doc("config", "photos", {"base": PHOTO_BASE, "photos": photos, "at": str(j.get("at") or "")[:10], "auto": auto, "branch": branch})
                print("car-photos.json: %d car photos" % len(photos))
            elif f.name == "weekly.json":
                topics = j.get("topics") if isinstance(j, dict) else None
                if not isinstance(topics, dict) or any(ch not in channels or not isinstance(v, dict) for ch, v in topics.items()):
                    raise ValueError("bad weekly topics")
                topics = {ch: {str(k): str(t)[:60] for k, t in v.items() if str(k) in "0123456" and str(t).strip()} for ch, v in topics.items()}
                cur = app.get_doc("config", "weekly")
                if cur is None or cur.get("by") == "u_planner":
                    app.set_doc("config", "weekly", {"topics": topics, "at": int(datetime.datetime.now().timestamp() * 1000), "by": "u_planner"})
                    print("weekly.json: weekly topics set for %d channels" % len(topics))
                else:
                    print("weekly.json: kept the topics edited on the web")
            elif f.name.startswith("month-"):
                month, rows, lives = plan_rows.clean_month(j, channels)
                gone = app.gone_clips()                    # a clip the team deleted stays deleted (it used to come back on the next plan change)
                rows = [r for r in rows if r["id"] not in gone]
                have = {d["id"]: d["data"] for d in app.list_col("clips")[0]}
                have_lives = {d["id"]: d["data"] for d in app.list_col("lives")[0]}
                print("%s: %d rows, added %d, refreshed %d, left alone %d, removed %d, lives added %d" % (
                    (f.name, len(rows)) + plan_rows.apply_month(month, rows, lives, have, have_lives, app.set_doc, app.delete_doc, today, "u_planner")))
            else:
                channel, rows = plan_rows.clean(j, channels)
                gone = app.gone_clips()
                rows = [r for r in rows if r["id"] not in gone]
                have = {d["id"]: d["data"] for d in app.list_col("clips")[0]}
                print("%s: %d rows, added %d, refreshed %d, left alone %d" % ((f.name, len(rows)) + plan_rows.apply(rows, channel, have, app.set_doc, today, "u_planner")))
            done += 1
        except (ValueError, UnicodeDecodeError) as e:
            print("%s: not applied (%s)" % (f.name, e))
        mark(f.name, sha)
    print("plan files applied: %d" % done)


def main(argv):
    cmd = argv[1] if len(argv) > 1 else ""
    if cmd == "adduser" and len(argv) == 4:
        adduser(argv[2], argv[3])
    elif cmd == "deluser" and len(argv) == 3:
        deluser(argv[2])
    elif cmd == "users":
        for u in app.users():
            print("%-20s %s" % (u["name"], u["role"]))
        if not app.users():
            print("(no users yet: open mode, this computer only)")
    elif cmd == "import" and len(argv) == 3:
        import_folder(argv[2])
    elif cmd == "export" and len(argv) == 3:
        Path(argv[2]).write_text(json.dumps(app.all_docs(), ensure_ascii=False, indent=1), encoding="utf8")
        print("written: " + argv[2])
    elif cmd == "pull-lead":
        print(app.run_lead_pull()["msg"])
    elif cmd == "import-plans" and len(argv) == 3:
        import_plans(argv[2])
    elif cmd == "pull-plan":
        pull_plan(argv[2] if len(argv) > 2 else None)
    elif cmd == "backup":
        print("written" if app.backup_now() else "today's backup already exists")
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv)

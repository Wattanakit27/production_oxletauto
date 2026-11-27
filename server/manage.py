# -*- coding: utf-8 -*-
"""Admin commands for the Oxlet Content Calendar server.

  python manage.py adduser <name> <viewer|editor|admin>   add a person or change their role/password (asks for the password)
  python manage.py deluser <name>
  python manage.py users
  python manage.py import <folder>      load documents exported from the Claude page: <folder>/<collection>/<id>.json
  python manage.py export <file.json>   write every document to one JSON file
  python manage.py pull-lead            read this month's leads from the company database now
  python manage.py backup               write today's database copy to data/backups
"""
import getpass
import json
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
    elif cmd == "backup":
        print("written" if app.backup_now() else "today's backup already exists")
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv)

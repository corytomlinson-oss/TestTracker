"""Push a markdown checklist to Test Tracker, or pull the results back.

    python sync_checklist.py push valdris path/to/cory-playthrough.md --name "Valdris ARPG"
    python sync_checklist.py pull valdris [--changed] [--out results.md]   (results and bugs)
    python sync_checklist.py fix 12 "What was fixed, and in which build"

Push keeps every existing check and note; new items are added and missing ones archived.
Stdlib only, so it runs anywhere. TESTTRACKER_URL overrides the default server.
"""
import argparse
import json
import os
import sys
import urllib.request

URL = os.environ.get("TESTTRACKER_URL", "http://webpi.local:8089")


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("push")
    p.add_argument("slug")
    p.add_argument("file")
    p.add_argument("--name")
    q = sub.add_parser("pull")
    q.add_argument("slug")
    q.add_argument("--changed", action="store_true", help="only items that were checked or have notes")
    q.add_argument("--out")
    f = sub.add_parser("fix", help="mark a bug fixed with a note")
    f.add_argument("bug_id", type=int)
    f.add_argument("note")
    f.add_argument("--status", default="fixed", choices=["open", "fixed", "closed"])
    a = ap.parse_args()

    if a.cmd == "fix":
        req = urllib.request.Request(f"{URL}/api/bugs/{a.bug_id}", method="PATCH",
                                     data=json.dumps({"status": a.status, "fix_note": a.note}).encode(),
                                     headers={"Content-Type": "application/json"})
        r = json.load(urllib.request.urlopen(req, timeout=30))
        print(f"bug #{r['id']} -> {r['status']}: {r['title']}")
        return 0

    if a.cmd == "push":
        body = {"markdown": open(a.file, encoding="utf-8").read(), "source": os.path.abspath(a.file)}
        if a.name:
            body["name"] = a.name
        req = urllib.request.Request(f"{URL}/api/projects/{a.slug}/import", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        r = json.load(urllib.request.urlopen(req, timeout=30))
        print(f"{r['slug']}: {r['added']} added, {r['updated']} kept, {r['removed']} removed -> {URL}/#/p/{r['slug']}")
    else:
        text = urllib.request.urlopen(f"{URL}/api/projects/{a.slug}/export.md"
                                      f"{'?only_changed=true' if a.changed else ''}", timeout=30).read().decode()
        if a.out:
            open(a.out, "w", encoding="utf-8").write(text)
        else:
            sys.stdout.reconfigure(encoding="utf-8")
            print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

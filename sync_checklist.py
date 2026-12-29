"""Push a markdown checklist to Test Tracker, or pull the results back.

    python sync_checklist.py push valdris path/to/cory-playthrough.md --name "Valdris ARPG"
    python sync_checklist.py pull valdris [--changed] [--out results.md]   (results and bugs)
    python sync_checklist.py fix 12 "What was fixed, and in which build"

Push keeps every existing check and note; new items are added and missing ones archived.
Pictures: ![caption](relative/path.png) in the markdown (path relative to the file) are uploaded on push and
shown in the item; the tracker's copy points at /media/<slug>/<file name>.
Stdlib only, so it runs anywhere. TESTTRACKER_URL overrides the default server.
"""
import argparse
import json
import os
import re
import sys
import urllib.request

URL = os.environ.get("TESTTRACKER_URL", "http://homehub.local:8089")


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
        markdown = open(a.file, encoding="utf-8").read()
        body = {"markdown": markdown, "source": os.path.abspath(a.file)}
        if a.name:
            body["name"] = a.name
        req = urllib.request.Request(f"{URL}/api/projects/{a.slug}/import", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        r = json.load(urllib.request.urlopen(req, timeout=30))
        print(f"{r['slug']}: {r['added']} added, {r['updated']} kept, {r['removed']} removed -> {URL}/#/p/{r['slug']}")
        local = _upload_pictures(r["slug"], markdown, os.path.dirname(os.path.abspath(a.file)))
        if local != markdown:  # second import with the pictures pointing at the server's copies
            body["markdown"] = local
            req = urllib.request.Request(f"{URL}/api/projects/{r['slug']}/import", data=json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"}, method="POST")
            urllib.request.urlopen(req, timeout=30).read()
    else:
        text = urllib.request.urlopen(f"{URL}/api/projects/{a.slug}/export.md"
                                      f"{'?only_changed=true' if a.changed else ''}", timeout=30).read().decode()
        if a.out:
            open(a.out, "w", encoding="utf-8").write(text)
        else:
            sys.stdout.reconfigure(encoding="utf-8")
            print(text)
    return 0


def _upload_pictures(slug: str, markdown: str, base: str) -> str:
    """Upload every ![caption](local path) picture and point it at the tracker's copy."""
    sent = {}

    def swap(m):
        cap, path = m.group(1), m.group(2)
        if path.startswith(("/", "http:", "https:")):
            return m.group(0)
        full = os.path.normpath(os.path.join(base, path))
        if full not in sent:
            name = re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(full))
            with open(full, "rb") as f:
                req = urllib.request.Request(f"{URL}/api/projects/{slug}/media/{name}", data=f.read(), method="PUT",
                                             headers={"Content-Type": "application/octet-stream"})
            sent[full] = json.load(urllib.request.urlopen(req, timeout=60))["url"]
        return f"![{cap}]({sent[full]})"

    out = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)\)", swap, markdown)
    if sent:
        print(f"{len(sent)} picture(s) uploaded")
    return out


if __name__ == "__main__":
    raise SystemExit(main())

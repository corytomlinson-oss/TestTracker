"""TestTracker: checklists for any project, imported from markdown and checked off on a phone."""
import os
import re
import shutil
import time
from contextlib import asynccontextmanager

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse

from . import db
from .parser import norm, parse

@asynccontextmanager
async def _lifespan(_app):
    db.init()
    yield


app = FastAPI(title="TestTracker", lifespan=_lifespan)
STATIC = os.path.join(os.path.dirname(__file__), "static")
STATUSES = ("open", "done", "issue", "skip")
# Pictures for checklist items (screenshots to review), next to the database so a deploy of app/ keeps them.
MEDIA = os.environ.get("TESTTRACKER_MEDIA", os.path.join(os.path.dirname(os.path.abspath(db.DB_PATH)), "media"))
MEDIA_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp"}
MEDIA_MAX = 8 * 1024 * 1024


def slugify(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "project"


def _project(c, slug: str):
    p = c.execute("SELECT * FROM projects WHERE slug = ?", (slug,)).fetchone()
    if p is None:
        raise HTTPException(404, f"No project '{slug}'")
    return p


def _counts(c, pid: int) -> dict:
    rows = c.execute("SELECT status, is_new, COUNT(*) n FROM items WHERE project_id = ? AND archived = 0 "
                     "GROUP BY status, is_new", (pid,)).fetchall()
    out = {s: 0 for s in STATUSES}
    out["new_open"] = 0
    for r in rows:
        out[r["status"]] += r["n"]
        if r["is_new"] and r["status"] == "open":
            out["new_open"] += r["n"]
    out["total"] = sum(out[s] for s in STATUSES)
    b = {r["status"]: r["n"] for r in c.execute(
        "SELECT status, COUNT(*) n FROM bugs WHERE project_id = ? GROUP BY status", (pid,)).fetchall()}
    out["bugs_open"], out["bugs_fixed"], out["bugs_closed"] = b.get("open", 0), b.get("fixed", 0), b.get("closed", 0)
    return out


# ---------------------------------------------------------------- pages

@app.get("/", include_in_schema=False)
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))


@app.get("/health")
def health():
    return {"ok": True}


# ---------------------------------------------------------------- projects

@app.get("/api/projects")
def list_projects():
    with db.conn() as c:
        ps = c.execute("SELECT * FROM projects ORDER BY updated DESC").fetchall()
        return [{"slug": p["slug"], "name": p["name"], "updated": p["updated"], "counts": _counts(c, p["id"])}
                for p in ps]


@app.post("/api/projects")
def create_project(body: dict = Body(...)):
    name = str(body.get("name", "")).strip()
    if not name:
        raise HTTPException(400, "name is required")
    slug = slugify(str(body.get("slug") or name))
    with db.conn() as c:
        if c.execute("SELECT 1 FROM projects WHERE slug = ?", (slug,)).fetchone():
            raise HTTPException(409, f"'{slug}' already exists")
        t = db.now()
        c.execute("INSERT INTO projects (slug, name, created, updated) VALUES (?, ?, ?, ?)", (slug, name, t, t))
    return {"slug": slug}


@app.get("/api/projects/{slug}")
def get_project(slug: str):
    with db.conn() as c:
        p = _project(c, slug)
        secs = c.execute("SELECT * FROM sections WHERE project_id = ? ORDER BY archived, position, id",
                         (p["id"],)).fetchall()
        items = c.execute("SELECT * FROM items WHERE project_id = ? ORDER BY position, id", (p["id"],)).fetchall()
        by_sec: dict = {}
        removed = []
        for it in items:
            d = _item(it)
            if it["archived"]:
                removed.append(d)
            else:
                by_sec.setdefault(it["section_id"], []).append(d)
        out = []
        for s in secs:
            its = by_sec.pop(s["id"], [])
            if s["archived"] and not its:
                continue
            out.append({"id": s["id"], "title": s["title"], "notes": s["notes"], "items": its})
        loose = [i for k, v in by_sec.items() for i in v]
        if loose:
            out.append({"id": None, "title": "Other", "notes": "", "items": loose})
        bugs = [_bug(b) for b in c.execute(
            "SELECT b.*, COALESCE(i.text, '') item_text FROM bugs b LEFT JOIN items i ON i.id = b.item_id "
            "WHERE b.project_id = ? ORDER BY CASE b.status WHEN 'open' THEN 0 WHEN 'fixed' THEN 1 ELSE 2 END, "
            "CASE b.severity WHEN 'blocker' THEN 0 WHEN 'normal' THEN 1 ELSE 2 END, b.id DESC",
            (p["id"],)).fetchall()]
        return {"slug": p["slug"], "name": p["name"], "intro": p["intro"], "source": p["source"],
                "updated": p["updated"], "counts": _counts(c, p["id"]), "sections": out, "removed": removed,
                "bugs": bugs}


@app.patch("/api/projects/{slug}")
def rename_project(slug: str, body: dict = Body(...)):
    with db.conn() as c:
        p = _project(c, slug)
        name = str(body.get("name", p["name"])).strip() or p["name"]
        c.execute("UPDATE projects SET name = ?, updated = ? WHERE id = ?", (name, db.now(), p["id"]))
    return {"ok": True}


@app.delete("/api/projects/{slug}")
def delete_project(slug: str):
    with db.conn() as c:
        p = _project(c, slug)
        c.execute("DELETE FROM bugs WHERE project_id = ?", (p["id"],))
        c.execute("DELETE FROM items WHERE project_id = ?", (p["id"],))
        c.execute("DELETE FROM sections WHERE project_id = ?", (p["id"],))
        c.execute("DELETE FROM projects WHERE id = ?", (p["id"],))
    shutil.rmtree(_media_dir(slug), ignore_errors=True)
    return {"ok": True}


# ---------------------------------------------------------------- media (pictures in items)

def _media_dir(slug: str) -> str:
    return os.path.join(MEDIA, slugify(slug))


def _media_path(slug: str, name: str) -> str:
    ext = os.path.splitext(name)[1].lower()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,120}", name) or ext not in MEDIA_TYPES:
        raise HTTPException(400, "Use a plain file name ending in .png, .jpg, .gif or .webp")
    return os.path.join(_media_dir(slug), name)


@app.put("/api/projects/{slug}/media/{name}")
async def upload_media(slug: str, name: str, request: Request):
    """Store a picture; markdown can then show it with ![caption](/media/<slug>/<name>)."""
    path = _media_path(slug, name)
    with db.conn() as c:
        _project(c, slug)
    data = await request.body()
    if not data or len(data) > MEDIA_MAX:
        raise HTTPException(400, "Empty or larger than 8 MB")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "wb") as f:
        f.write(data)
    os.replace(path + ".tmp", path)
    return {"url": f"/media/{slugify(slug)}/{name}", "bytes": len(data)}


@app.get("/media/{slug}/{name}", include_in_schema=False)
def get_media(slug: str, name: str):
    path = _media_path(slug, name)
    if not os.path.isfile(path):
        raise HTTPException(404, "No such picture")
    return FileResponse(path, media_type=MEDIA_TYPES[os.path.splitext(name)[1].lower()],
                        headers={"Cache-Control": "no-cache"})


@app.post("/api/projects/{slug}/reset")
def reset_project(slug: str):
    """Mark every item open again and clear notes (start a fresh test pass)."""
    with db.conn() as c:
        p = _project(c, slug)
        c.execute("UPDATE items SET status = 'open', note = '', completed = NULL, updated = ? WHERE project_id = ?",
                  (db.now(), p["id"]))
    return {"ok": True}


# ---------------------------------------------------------------- markdown import / export

@app.post("/api/projects/{slug}/import")
def import_markdown(slug: str, body: dict = Body(...)):
    """Sync a project with a markdown checklist. Matching items keep their status and notes; new ones are
    added; items no longer in the file are archived (kept, shown under 'Removed')."""
    md = str(body.get("markdown", ""))
    if not md.strip():
        raise HTTPException(400, "markdown is required")
    doc = parse(md)
    slug = slugify(slug)
    t = db.now()
    added = updated = removed = 0
    with db.conn() as c:
        p = c.execute("SELECT * FROM projects WHERE slug = ?", (slug,)).fetchone()
        name = str(body.get("name") or (p["name"] if p else "") or doc["title"] or slug)
        if p is None:
            c.execute("INSERT INTO projects (slug, name, created, updated) VALUES (?, ?, ?, ?)", (slug, name, t, t))
            p = c.execute("SELECT * FROM projects WHERE slug = ?", (slug,)).fetchone()
        pid = p["id"]
        c.execute("UPDATE projects SET name = ?, intro = ?, source = ?, updated = ? WHERE id = ?",
                  (name, "\n".join(doc["intro"]), str(body.get("source", p["source"])), t, pid))

        old_secs = {norm(s["title"]): s["id"] for s in
                    c.execute("SELECT id, title FROM sections WHERE project_id = ?", (pid,)).fetchall()}
        used_secs = set()
        old_items = c.execute("SELECT * FROM items WHERE project_id = ? AND manual = 0", (pid,)).fetchall()
        by_key = {r["key"]: r for r in old_items}
        matched = set()
        new_keys = {i["key"] for x in doc["sections"] for i in x["items"]}

        pos = 0
        for si, s in enumerate(doc["sections"]):
            sk = norm(s["title"])
            sid = old_secs.get(sk)
            if sid is None or sid in used_secs:
                sid = c.execute("INSERT INTO sections (project_id, title, notes, position) VALUES (?, ?, ?, ?)",
                                (pid, s["title"], "\n".join(s["notes"]), si)).lastrowid
            else:
                c.execute("UPDATE sections SET title = ?, notes = ?, position = ?, archived = 0 WHERE id = ?",
                          (s["title"], "\n".join(s["notes"]), si, sid))
            used_secs.add(sid)
            for it in s["items"]:
                pos += 1
                row = by_key.get(it["key"])
                if row is None or row["id"] in matched:
                    # The section may have been renamed: fall back to the item's lead text, if unique.
                    cands = [r for r in old_items if r["lead"] == it["lead"] and r["id"] not in matched
                             and r["key"] not in new_keys]
                    row = cands[0] if len(cands) == 1 else None
                vals = (sid, it["key"], it["lead"], it["text"], "\n".join(it["details"]), int(it["new"]), pos)
                if row is None:
                    st = "done" if it["checked"] else "open"
                    c.execute("INSERT INTO items (project_id, section_id, key, lead, text, details, is_new, position,"
                              " status, created, updated, completed) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                              (pid, *vals, st, t, t, t if st == "done" else None))
                    added += 1
                else:
                    matched.add(row["id"])
                    c.execute("UPDATE items SET section_id=?, key=?, lead=?, text=?, details=?, is_new=?, position=?,"
                              " archived = 0 WHERE id = ?", (*vals, row["id"]))
                    updated += 1
        for r in old_items:
            if r["id"] not in matched and not r["archived"]:
                c.execute("UPDATE items SET archived = 1 WHERE id = ?", (r["id"],))
                removed += 1
        for sid in set(old_secs.values()) - used_secs:
            c.execute("UPDATE sections SET archived = 1 WHERE id = ?", (sid,))
    return {"slug": slug, "added": added, "updated": updated, "removed": removed}


@app.get("/api/projects/{slug}/export.md", response_class=PlainTextResponse)
def export_markdown(slug: str, only_changed: bool = False):
    """The checklist with results: [x] done, [!] issue, [-] skipped, notes under each item."""
    data = get_project(slug)
    mark = {"open": "[ ]", "done": "[x]", "issue": "[!]", "skip": "[-]"}
    k = data["counts"]
    lines = [f"# {data['name']}: results", "",
             f"Exported {time.strftime('%Y-%m-%d %H:%M')}. {k['done']} of {k['total']} done, "
             f"{k['issue']} issues, {k['skip']} skipped, {k['open']} open.",
             "Legend: [x] done, [!] issue, [-] skipped, [ ] open.", ""]
    for s in data["sections"]:
        its = [i for i in s["items"] if not only_changed or i["status"] != "open" or i["note"]]
        if not its:
            continue
        lines += [f"## {s['title']}", ""]
        for i in its:
            lines.append(f"- {mark[i['status']]} {i['text']}")
            if i["note"]:
                for n in i["note"].splitlines():
                    lines.append(f"  - Note: {n}")
        lines.append("")
    bugs = [b for b in data["bugs"] if not only_changed or b["status"] != "closed"]
    if bugs:
        lines += ["## Bugs", "", "Status: open (new), fixed (awaiting a check), closed.", ""]
        for b in bugs:
            ref = f" (on: {b['item_text'][:80]})" if b["item_text"] else ""
            lines.append(f"- **#{b['id']} [{b['status']}, {b['severity']}]** {b['title']}{ref}")
            for d in b["details"].splitlines():
                lines.append(f"  - {d}")
            if b["fix_note"]:
                lines.append(f"  - Fix: {b['fix_note']}")
        lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------- bugs

BUG_STATUSES = ("open", "fixed", "closed")
SEVERITIES = ("minor", "normal", "blocker")


def _bug(r) -> dict:
    return {"id": r["id"], "item_id": r["item_id"], "title": r["title"], "details": r["details"],
            "severity": r["severity"], "status": r["status"], "fix_note": r["fix_note"],
            "created": r["created"], "updated": r["updated"], "fixed": r["fixed"],
            "item_text": r["item_text"] if "item_text" in r.keys() else ""}


def _bug_row(c, bid: int):
    return c.execute("SELECT b.*, COALESCE(i.text, '') item_text FROM bugs b LEFT JOIN items i ON i.id = b.item_id "
                     "WHERE b.id = ?", (bid,)).fetchone()


@app.get("/api/projects/{slug}/bugs")
def list_bugs(slug: str, status: str = ""):
    return [b for b in get_project(slug)["bugs"] if not status or b["status"] == status]


@app.post("/api/projects/{slug}/bugs")
def add_bug(slug: str, body: dict = Body(...)):
    title = str(body.get("title", "")).strip()
    if not title:
        raise HTTPException(400, "title is required")
    sev = str(body.get("severity", "normal"))
    if sev not in SEVERITIES:
        raise HTTPException(400, f"severity must be one of {SEVERITIES}")
    t = db.now()
    with db.conn() as c:
        p = _project(c, slug)
        item_id = body.get("item_id")
        if item_id is not None and not c.execute("SELECT 1 FROM items WHERE id = ? AND project_id = ?",
                                                 (item_id, p["id"])).fetchone():
            item_id = None
        bid = c.execute("INSERT INTO bugs (project_id, item_id, title, details, severity, created, updated)"
                        " VALUES (?,?,?,?,?,?,?)", (p["id"], item_id, title, str(body.get("details", "")).strip(),
                                                    sev, t, t)).lastrowid
        c.execute("UPDATE projects SET updated = ? WHERE id = ?", (t, p["id"]))
        return _bug(_bug_row(c, bid))


@app.patch("/api/bugs/{bid}")
def update_bug(bid: int, body: dict = Body(...)):
    with db.conn() as c:
        r = _bug_row(c, bid)
        if r is None:
            raise HTTPException(404, "No such bug")
        status = str(body.get("status", r["status"]))
        sev = str(body.get("severity", r["severity"]))
        if status not in BUG_STATUSES or sev not in SEVERITIES:
            raise HTTPException(400, f"status in {BUG_STATUSES}, severity in {SEVERITIES}")
        t = db.now()
        fixed = r["fixed"] if status == r["status"] else (t if status != "open" else None)
        c.execute("UPDATE bugs SET title = ?, details = ?, severity = ?, status = ?, fix_note = ?, updated = ?,"
                  " fixed = ? WHERE id = ?",
                  (str(body.get("title", r["title"])).strip() or r["title"], str(body.get("details", r["details"])),
                   sev, status, str(body.get("fix_note", r["fix_note"])), t, fixed, bid))
        c.execute("UPDATE projects SET updated = ? WHERE id = ?", (t, r["project_id"]))
        return _bug(_bug_row(c, bid))


@app.delete("/api/bugs/{bid}")
def delete_bug(bid: int):
    with db.conn() as c:
        c.execute("DELETE FROM bugs WHERE id = ?", (bid,))
    return {"ok": True}


# ---------------------------------------------------------------- items

def _item(r) -> dict:
    return {"id": r["id"], "section_id": r["section_id"], "text": r["text"],
            "details": [d for d in r["details"].split("\n") if d], "is_new": bool(r["is_new"]),
            "status": r["status"], "note": r["note"], "manual": bool(r["manual"]),
            "updated": r["updated"], "completed": r["completed"]}


@app.post("/api/projects/{slug}/items")
def add_item(slug: str, body: dict = Body(...)):
    """Add one item by hand. `section` is a title (created if missing)."""
    text = str(body.get("text", "")).strip()
    if not text:
        raise HTTPException(400, "text is required")
    t = db.now()
    with db.conn() as c:
        p = _project(c, slug)
        title = str(body.get("section") or "Added").strip()
        s = c.execute("SELECT id FROM sections WHERE project_id = ? AND title = ?", (p["id"], title)).fetchone()
        if s is None:
            n = c.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM sections WHERE project_id = ?",
                          (p["id"],)).fetchone()[0]
            sid = c.execute("INSERT INTO sections (project_id, title, position) VALUES (?, ?, ?)",
                            (p["id"], title, n)).lastrowid
        else:
            sid = s["id"]
            c.execute("UPDATE sections SET archived = 0 WHERE id = ?", (sid,))
        pos = c.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM items WHERE project_id = ?",
                        (p["id"],)).fetchone()[0]
        details = body.get("details", [])
        if isinstance(details, list):
            details = "\n".join(str(d) for d in details)
        iid = c.execute("INSERT INTO items (project_id, section_id, key, text, details, is_new, position, manual,"
                        " created, updated) VALUES (?,?,?,?,?,?,?,1,?,?)",
                        (p["id"], sid, f"manual-{time.time_ns()}", text, str(details),
                         int(bool(body.get("is_new", True))), pos, t, t)).lastrowid
        c.execute("UPDATE projects SET updated = ? WHERE id = ?", (t, p["id"]))
    return {"id": iid}


@app.patch("/api/items/{iid}")
def update_item(iid: int, body: dict = Body(...)):
    with db.conn() as c:
        r = c.execute("SELECT * FROM items WHERE id = ?", (iid,)).fetchone()
        if r is None:
            raise HTTPException(404, "No such item")
        status = str(body.get("status", r["status"]))
        if status not in STATUSES:
            raise HTTPException(400, f"status must be one of {STATUSES}")
        note = str(body.get("note", r["note"]))
        text = str(body.get("text", r["text"])).strip() or r["text"]
        t = db.now()
        completed = r["completed"] if status == r["status"] else (t if status != "open" else None)
        c.execute("UPDATE items SET status = ?, note = ?, text = ?, updated = ?, completed = ? WHERE id = ?",
                  (status, note, text, t, completed, iid))
        c.execute("UPDATE projects SET updated = ? WHERE id = ?", (t, r["project_id"]))
        return _item(c.execute("SELECT * FROM items WHERE id = ?", (iid,)).fetchone())


@app.delete("/api/items/{iid}")
def delete_item(iid: int):
    with db.conn() as c:
        c.execute("DELETE FROM items WHERE id = ?", (iid,))
    return {"ok": True}

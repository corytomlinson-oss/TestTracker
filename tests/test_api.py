import os, tempfile
os.environ["TESTTRACKER_DB"] = os.path.join(tempfile.mkdtemp(), "t.db")
from fastapi.testclient import TestClient
from app.main import app

V1 = "# P\n## A (NEW)\n- [ ] **One:** x\n- [ ] **Two:** y\n## B\n- [ ] **Three:** z\n"
V2 = "# P\n## A\n- [ ] **One:** x changed\n## B renamed\n- [ ] **Three:** z\n- [ ] **Four:** w\n"

def test_import_keeps_state():
    with TestClient(app) as c:
        r = c.post("/api/projects/demo/import", json={"markdown": V1}).json()
        assert r["added"] == 3
        p = c.get("/api/projects/demo").json()
        one = p["sections"][0]["items"][0]
        three = p["sections"][1]["items"][0]
        c.patch(f"/api/items/{one['id']}", json={"status": "done", "note": "good"})
        c.patch(f"/api/items/{three['id']}", json={"status": "issue"})
        r = c.post("/api/projects/demo/import", json={"markdown": V2}).json()
        assert (r["added"], r["updated"], r["removed"]) == (1, 2, 1)
        p = c.get("/api/projects/demo").json()
        items = {i["text"]: i for s in p["sections"] for i in s["items"]}
        assert items["**One:** x changed"]["status"] == "done" and items["**One:** x changed"]["note"] == "good"
        assert items["**Three:** z"]["status"] == "issue"
        assert len(p["removed"]) == 1 and p["counts"]["total"] == 3
        c.post("/api/projects/demo/items", json={"section": "Mine", "text": "hand added"})
        c.post("/api/projects/demo/import", json={"markdown": V2})
        p = c.get("/api/projects/demo").json()
        assert any(i["text"] == "hand added" for s in p["sections"] for i in s["items"])
        md = c.get("/api/projects/demo/export.md").text
        assert "- [x] **One:** x changed" in md and "Note: good" in md and "- [!] **Three:** z" in md


def test_bugs():
    with TestClient(app) as c:
        c.post("/api/projects/bugproj/import", json={"markdown": V1})
        item = c.get("/api/projects/bugproj").json()["sections"][0]["items"][0]
        b = c.post("/api/projects/bugproj/bugs", json={"title": "Crash on boss", "details": "floor 3",
                                                       "severity": "blocker", "item_id": item["id"]}).json()
        assert b["status"] == "open" and b["item_text"] == item["text"]
        assert c.get("/api/projects/bugproj").json()["counts"]["bugs_open"] == 1
        b = c.patch(f"/api/bugs/{b['id']}", json={"status": "fixed", "fix_note": "null check"}).json()
        assert b["status"] == "fixed" and b["fixed"]
        md = c.get("/api/projects/bugproj/export.md").text
        assert "[fixed, blocker]** Crash on boss" in md and "Fix: null check" in md
        assert c.post("/api/projects/bugproj/bugs", json={"title": "x", "severity": "huge"}).status_code == 400


def test_media():
    with TestClient(app) as c:
        c.post("/api/projects/pics/import", json={"markdown": V1})
        png = b"\x89PNG\r\n\x1a\nfake"
        r = c.put("/api/projects/pics/media/shot_1.png", content=png).json()
        assert r["url"] == "/media/pics/shot_1.png"
        g = c.get("/media/pics/shot_1.png")
        assert g.status_code == 200 and g.content == png and g.headers["content-type"] == "image/png"
        assert c.put("/api/projects/pics/media/..%2Fx.png", content=png).status_code in (400, 404)
        assert c.put("/api/projects/pics/media/a.exe", content=png).status_code == 400
        assert c.put("/api/projects/nope/media/a.png", content=png).status_code == 404
        assert c.get("/media/pics/missing.png").status_code == 404
        c.delete("/api/projects/pics")
        assert c.get("/media/pics/shot_1.png").status_code == 404

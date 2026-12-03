from app.parser import parse

DOC = """# Title

Intro line.

## 1. First (NEW)

Section note.

- [ ] **Wolves:** a red line shows. **(P10.3)**
  - sub detail
- [x] Already done thing
- not a checkbox

## 2. Second
### Sub
- [ ] **NEW: Frank** frees.
"""

def test_parse():
    d = parse(DOC)
    assert d["title"] == "Title" and d["intro"] == ["Intro line."]
    s1, s2 = d["sections"]
    assert s1["title"] == "1. First (NEW)" and s1["new"]
    assert [i["checked"] for i in s1["items"]] == [False, True]
    assert s1["items"][0]["details"] == ["sub detail"]
    assert s1["items"][0]["key"] == "1 first|wolves"
    assert "- not a checkbox" in s1["notes"]
    assert s2["title"] == "2. Second › Sub" and s2["items"][0]["new"]
    assert s2["items"][0]["lead"] == "frank"

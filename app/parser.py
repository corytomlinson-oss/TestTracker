"""Markdown checklist parser.

Turns a checklist file (like a playthrough doc) into sections and items:
- `## Heading` starts a section; `### Sub` becomes "Heading › Sub".
- `- [ ] text` / `- [x] text` at the left margin is an item.
- Indented bullets under an item are its details.
- Any other text in a section is the section's notes; text before the first section is the intro.

Each item gets a stable `key` so a re-import keeps its check state and notes even when the
wording around it changes (NEW tags, parenthesized notes, section renames).
"""
import re

HEAD = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
CHECK = re.compile(r"^(\s*)[-*+]\s+\[( |x|X)\]\s+(.*)$")
BULLET = re.compile(r"^(\s+)[-*+]\s+(.*)$")
LEAD = re.compile(r"^\*\*(.+?)\*\*")


def norm(s: str) -> str:
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(r"\bNEW\b:?", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s.lower())
    return " ".join(s.split())


def lead_of(text: str) -> str:
    m = LEAD.match(text.strip())
    if m and norm(m.group(1)):
        return norm(m.group(1))
    return " ".join(norm(text).split()[:8])


def is_new(text: str) -> bool:
    return re.search(r"\bNEW\b", text) is not None


def parse(md: str) -> dict:
    title = ""
    intro: list[str] = []
    sections: list[dict] = []
    h2 = ""
    sec = None
    item = None
    for raw in md.splitlines():
        line = raw.rstrip()
        h = HEAD.match(line)
        if h:
            level, text = len(h.group(1)), h.group(2)
            item = None
            if level == 1:
                title = title or text
                continue
            if level == 2:
                h2 = text
                name = text
            else:
                name = f"{h2} › {text}" if h2 else text
            sec = {"title": name, "notes": [], "items": [], "new": is_new(text) or (level > 2 and is_new(h2))}
            sections.append(sec)
            continue
        c = CHECK.match(line)
        if c and (len(c.group(1)) == 0 or item is None):
            if sec is None:
                sec = {"title": "General", "notes": [], "items": [], "new": False}
                sections.append(sec)
            text = c.group(3).strip()
            item = {"text": text, "details": [], "checked": c.group(2) != " ",
                    "new": is_new(text) or sec["new"]}
            sec["items"].append(item)
            continue
        b = BULLET.match(line)
        if b and item is not None:
            item["details"].append(b.group(2).strip())
            continue
        if not line.strip():
            continue
        item = None
        (sec["notes"] if sec is not None else intro).append(line.strip())

    for s in sections:
        core = norm(s["title"])
        seen: dict[str, int] = {}
        for it in s["items"]:
            lead = lead_of(it["text"])
            k = f"{core}|{lead}"
            seen[k] = seen.get(k, 0) + 1
            if seen[k] > 1:
                k += f"#{seen[k]}"
            it["key"] = k
            it["lead"] = lead
    sections = [s for s in sections if s["items"] or s["notes"]]
    return {"title": title, "intro": intro, "sections": sections}

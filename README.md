# Test Tracker

Checklists for any project, checked off on a phone. Each project's list comes from a markdown file, such as a playtest
doc. When the file changes, you push it again: new items appear, and anything you already checked keeps its state and notes.

- **URL:** http://webpi.local:8089
- **Pi:** `/home/cory/HomeHub/TestTracker`, service `test-tracker`, data in `data/testtracker.db`
- **Stack:** FastAPI with stdlib sqlite3 and one vanilla-JS page (`app/static/index.html`). There's no build step, and the
  dependencies are kept small for the Pi Zero's memory.

## Using it

- **Check an item:** tap its box. Tap the item's text to add a note, or to mark it **Issue** or **Skip**.
- **Filters:** All, Open, NEW, Issues, Checked, and Bugs.
- **Bugs:** the red **🐞 Bug** button is always on screen, so you can log a bug while playing: a one-line summary,
  optional details, and a severity (minor, normal, or blocker). An item's own 🐞 button links the bug to that item.
  Bugs go from open, to fixed (Claude marks them with a note on the fix), to closed once you confirm. "Still broken"
  reopens a bug.
- **Pictures:** an item's detail can be a picture, `![caption](path/to/shot.png)` with the path relative to the
  markdown file. `sync_checklist.py push` uploads it (stored in `data/media/<slug>/`, served at `/media/<slug>/<file>`)
  and the item shows it; tap it to open it full size. Good for art or screenshots to review.
- **The ⋯ menu:** add an item by hand, update from markdown, export results, rename, start a fresh pass, or delete.

## The markdown format

```markdown
# Title (used as the name if none is given)

Intro text.

## Section
Notes about the section.

- [ ] **Short lead:** what to try. Items marked NEW get a badge.
  - indented bullets are the item's details
### Sub-section (shown as "Section › Sub-section")
- [ ] another item
```

Items are matched between imports by their section and their bold lead (or their first words). That means rewording
the rest of an item, or adding or removing "NEW" and parenthesized notes, keeps its state. If an item disappears from
the file, it isn't deleted: it moves to "no longer in the source file". Items you add by hand stay put.

## Syncing from a project (for Claude)

```bash
python C:/vs_workspace/HomeHub/TestTracker/sync_checklist.py push valdris docs/cory-playthrough.md --name "Valdris ARPG"
python C:/vs_workspace/HomeHub/TestTracker/sync_checklist.py pull valdris --changed      # results and bugs as markdown
python C:/vs_workspace/HomeHub/TestTracker/sync_checklist.py fix 12 "Fixed the null check (build m23)"
```

The bug API is `GET|POST /api/projects/{slug}/bugs` (`{title, details, severity, item_id}`), and `PATCH|DELETE /api/bugs/{id}`
(`{status, fix_note, ...}`).

The API is `POST /api/projects/{slug}/import` with `{"markdown": "...", "name": "..."}`, and
`GET /api/projects/{slug}/export.md[?only_changed=true]`. In the export, `[x]` is done, `[!]` an issue, `[-]` skipped,
and notes show as indented "Note:" lines.

## Deploying

```bash
pscp -pw <pw> -batch -r app requirements.txt cory@webpi.local:/home/cory/HomeHub/TestTracker/
plink -pw <pw> -batch cory@webpi.local 'sudo systemctl restart test-tracker'
```

Tests: `python -m pytest -q`.

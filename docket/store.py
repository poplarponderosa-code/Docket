"""SQLite storage for lists (tabs), items and settings. No Qt in here."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

PRIORITIES = ("High", "Med", "Low")

SCHEMA = """
CREATE TABLE IF NOT EXISTS tabs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    popped INTEGER NOT NULL DEFAULT 0,
    geometry TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'list',
    color TEXT NOT NULL DEFAULT '',
    collapsed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tab_id INTEGER NOT NULL REFERENCES tabs(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    due TEXT NOT NULL DEFAULT '',
    end_date TEXT NOT NULL DEFAULT '',
    priority INTEGER NOT NULL DEFAULT 1,
    notes TEXT NOT NULL DEFAULT '',
    reminder INTEGER NOT NULL DEFAULT 0,
    reminded INTEGER NOT NULL DEFAULT 0,
    remind_time TEXT NOT NULL DEFAULT '',
    done INTEGER NOT NULL DEFAULT 0,
    created TEXT NOT NULL DEFAULT '',
    position INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""

# Columns added in 1.1 (descriptions and the checklist timer). Added to older databases on start.
TAB_EXTRA = [('description', "TEXT NOT NULL DEFAULT ''"), ('timer_on', 'INTEGER NOT NULL DEFAULT 0'), ('time_limit', 'INTEGER NOT NULL DEFAULT 0'), ('timer_running', 'INTEGER NOT NULL DEFAULT 0'), ('timer_started', "TEXT NOT NULL DEFAULT ''"), ('timer_finished', "TEXT NOT NULL DEFAULT ''"), ('current_item', 'INTEGER NOT NULL DEFAULT 0'), ('heartbeat', "TEXT NOT NULL DEFAULT ''"), ('alerted', 'INTEGER NOT NULL DEFAULT 0'), ('categories', "TEXT NOT NULL DEFAULT ''"), ('show_category', 'INTEGER NOT NULL DEFAULT 0'), ('client', "TEXT NOT NULL DEFAULT ''"), ('template', "TEXT NOT NULL DEFAULT ''")]
ITEM_EXTRA = [('elapsed', 'REAL NOT NULL DEFAULT 0'), ('run_from', "TEXT NOT NULL DEFAULT ''"), ('started', "TEXT NOT NULL DEFAULT ''"), ('finished', "TEXT NOT NULL DEFAULT ''"), ('time_limit', 'INTEGER NOT NULL DEFAULT 0'), ('alerted', 'INTEGER NOT NULL DEFAULT 0'), ('category', "TEXT NOT NULL DEFAULT ''"), ('link', "TEXT NOT NULL DEFAULT ''"), ('keep_timing', 'INTEGER NOT NULL DEFAULT 0')]
TAB_FIELDS = {"name", "kind", "color", "description", "timer_on", "time_limit", "timer_running",
              "timer_started", "timer_finished", "current_item", "heartbeat", "alerted", "categories",
              "show_category", "client", "template"}

# Undo covers what a list holds, not window state (popped, geometry, pill) or the running timer.
UNDO_TAB_COLS = ["name", "position", "kind", "color", "description", "timer_on", "time_limit", "categories",
                 "show_category", "client", "template"]
UNDO_ITEM_COLS = ["tab_id", "name", "due", "end_date", "priority", "notes", "reminder", "reminded",
                  "remind_time", "done", "created", "position", "time_limit", "category", "link",
                  "keep_timing"]
_REMINDED = UNDO_ITEM_COLS.index("reminded") + 1          # +1: the id comes first in each row
UNDO_LIMIT = 50

ITEM_FIELDS = {"name", "due", "end", "priority", "notes", "reminder", "reminded", "remind_time", "done", "tab_id",
               "elapsed", "run_from", "started", "finished", "time_limit", "alerted", "category", "link",
               "keep_timing"}


def _short(name: str) -> str:
    name = " ".join((name or "").split())
    return f"“{name[:30]}…”" if len(name) > 30 else f"“{name}”"


def describe_change(before: tuple, after: tuple) -> str:
    """A short name for what changed between two undo snapshots, e.g. "delete “Milk”"."""
    tb, ta = {r[0]: r for r in before[0]}, {r[0]: r for r in after[0]}
    ib, ia = {r[0]: r for r in before[1]}, {r[0]: r for r in after[1]}
    name = 1 + UNDO_ITEM_COLS.index("name")
    tab_col = 1 + UNDO_ITEM_COLS.index("tab_id")
    done = 1 + UNDO_ITEM_COLS.index("done")
    pos = 1 + UNDO_ITEM_COLS.index("position")
    gone_tabs, new_tabs = set(tb) - set(ta), set(ta) - set(tb)
    if gone_tabs:
        return "delete list " + _short(tb[min(gone_tabs)][1]) if len(gone_tabs) == 1 else "delete lists"
    if new_tabs:
        return "new list " + _short(ta[min(new_tabs)][1]) if len(new_tabs) == 1 else f"add {len(new_tabs)} lists"
    gone, new = set(ib) - set(ia), set(ia) - set(ib)
    if gone:
        return f"delete {_short(ib[min(gone)][name])}" if len(gone) == 1 else f"delete {len(gone)} items"
    if new:
        return f"add {_short(ia[min(new)][name])}" if len(new) == 1 else f"add {len(new)} items"
    changed = [i for i in ia if ia[i] != ib[i]]
    moved = [i for i in changed if ia[i][tab_col] != ib[i][tab_col]]
    if moved:
        return f"move {_short(ia[moved[0]][name])}" if len(moved) == 1 else f"move {len(moved)} items"
    ticked = [i for i in changed if ia[i][done] != ib[i][done]]
    if ticked:
        what = "tick" if ia[ticked[0]][done] else "untick"
        return f"{what} {_short(ia[ticked[0]][name])}" if len(ticked) == 1 else f"{what} {len(ticked)} items"
    if changed and all(ia[i][:pos] + ia[i][pos + 1:] == ib[i][:pos] + ib[i][pos + 1:] for i in changed):
        return "reorder items"
    if changed:
        return f"edit {_short(ia[changed[0]][name])}" if len(changed) == 1 else f"edit {len(changed)} items"
    renamed = [t for t in ta if ta[t][1] != tb[t][1]]
    if renamed:
        return "rename list " + _short(ta[renamed[0]][1])
    return "list change"


@dataclass
class Tab:
    id: int
    name: str
    position: int = 0
    popped: bool = False
    geometry: str = ""
    kind: str = "list"      # "list" (dates & priority) or "checklist"
    color: str = ""         # a key from themes.LIST_COLORS, or "" for the theme accent
    collapsed: bool = False # shown as a pill (pop-out windows)
    description: str = ""
    timer_on: bool = False   # checklist timer switched on (shows the Time column)
    time_limit: int = 0      # seconds for the whole checklist, 0 = none
    timer_running: bool = False
    timer_started: str = ""  # ISO date-time the checklist's timer first started
    timer_finished: str = ""
    current_item: int = 0    # step chosen with its ▶ (0 = the top unticked step)
    heartbeat: str = ""      # last time the running timer was seen alive
    alerted: bool = False    # whole-checklist time-up alert already shown
    categories: str = ""     # this checklist's categories, as a JSON list of names
    show_category: bool = False  # Category column shown
    client: str = ""         # short client label (Pro), never contact details
    template: str = ""       # "Name vX" of the template this checklist was loaded from

    @property
    def category_list(self) -> list[str]:
        try:
            value = json.loads(self.categories) if self.categories else []
        except ValueError:
            return []
        return [str(c) for c in value if str(c).strip()]

    @property
    def is_checklist(self) -> bool:
        return self.kind == "checklist"


@dataclass
class Item:
    id: int
    tab_id: int
    name: str
    due: str = ""          # ISO date or ""
    end: str = ""          # ISO date or "" (end of a range)
    priority: int = 1      # 0 High, 1 Med, 2 Low
    notes: str = ""
    reminder: bool = False
    reminded: bool = False
    done: bool = False
    created: str = ""
    remind_time: str = ""   # "HH:MM", or "" to use the default from Settings
    position: int = 0       # manual order (used by checklists)
    elapsed: float = 0.0     # seconds recorded, not counting a run in progress
    run_from: str = ""       # ISO date-time the current run began ("" = not running)
    started: str = ""        # first started
    finished: str = ""       # ticked off
    time_limit: int = 0      # seconds, 0 = none
    alerted: bool = False    # time-up alert already shown
    category: str = ""       # one of its checklist's categories, or ""
    link: str = ""           # a web address, folder or file to open
    keep_timing: bool = False  # its timer carries on while the PC is locked or asleep


class Store:
    """Change listeners get the tab id that changed, or None for list-level changes.

    quiet=True changes (typing in notes, editing dates in an open row) skip the
    change listeners, so the open row isn't rebuilt under the cursor, but still
    reach the "dirty" listeners used for backups and counts.
    """

    def __init__(self, path: str | Path = ":memory:"):
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA)
        self._migrate()
        self.db.commit()
        self._listeners: list[Callable[[int | None], None]] = []
        self._dirty_listeners: list[Callable[[], None]] = []
        # Undo (this session only): each step holds the lists as they were before a change.
        self._undo: list[tuple[str, tuple]] = []
        self._redo: list[tuple[str, tuple]] = []
        self._group = 0
        self._next_label = ""
        self._restoring = False
        self._last = self._content()

    def _migrate(self) -> None:
        cols = {r["name"] for r in self.db.execute("PRAGMA table_info(items)")}
        if "remind_time" not in cols:
            self.db.execute("ALTER TABLE items ADD COLUMN remind_time TEXT NOT NULL DEFAULT ''")
        if "position" not in cols:
            self.db.execute("ALTER TABLE items ADD COLUMN position INTEGER NOT NULL DEFAULT 0")
            self.db.execute("UPDATE items SET position = id")
        tcols = {r["name"] for r in self.db.execute("PRAGMA table_info(tabs)")}
        if "kind" not in tcols:
            self.db.execute("ALTER TABLE tabs ADD COLUMN kind TEXT NOT NULL DEFAULT 'list'")
        if "color" not in tcols:
            self.db.execute("ALTER TABLE tabs ADD COLUMN color TEXT NOT NULL DEFAULT ''")
        if "collapsed" not in tcols:
            self.db.execute("ALTER TABLE tabs ADD COLUMN collapsed INTEGER NOT NULL DEFAULT 0")
        for name, decl in TAB_EXTRA:
            if name not in tcols:
                self.db.execute(f"ALTER TABLE tabs ADD COLUMN {name} {decl}")
        cols = {r["name"] for r in self.db.execute("PRAGMA table_info(items)")}
        for name, decl in ITEM_EXTRA:
            if name not in cols:
                self.db.execute(f"ALTER TABLE items ADD COLUMN {name} {decl}")

    def close(self) -> None:
        self.db.commit()
        self.db.close()

    # ---- notifications -----------------------------------------------------
    def subscribe(self, cb: Callable[[int | None], None]) -> None:
        self._listeners.append(cb)

    def subscribe_dirty(self, cb: Callable[[], None]) -> None:
        self._dirty_listeners.append(cb)

    def _emit(self, tab_id: int | None, quiet: bool = False, dirty: bool = True) -> None:
        self.db.commit()
        if dirty and not self._restoring:
            self._record()
        if not quiet:
            for cb in list(self._listeners):
                cb(tab_id)
        if dirty:
            for cb in list(self._dirty_listeners):
                cb()

    # ---- undo / redo ---------------------------------------------------------
    def _content(self) -> tuple:
        tabs = tuple(tuple(r) for r in self.db.execute(
            f"SELECT id, {', '.join(UNDO_TAB_COLS)} FROM tabs ORDER BY id"))
        items = tuple(tuple(r) for r in self.db.execute(
            f"SELECT id, {', '.join(UNDO_ITEM_COLS)} FROM items ORDER BY id"))
        return tabs, items

    @staticmethod
    def _same(a: tuple, b: tuple) -> bool:
        """Equal apart from 'reminded' (set by a reminder going off, which isn't something to undo)."""
        if a[0] != b[0] or len(a[1]) != len(b[1]):
            return False
        strip = lambda rows: [r[:_REMINDED] + r[_REMINDED + 1:] for r in rows]      # noqa: E731
        return strip(a[1]) == strip(b[1])

    def _record(self) -> None:
        if self._group:
            return
        now = self._content()
        if not self._same(now, self._last):
            self._undo.append((self._next_label or describe_change(self._last, now), self._last))
            del self._undo[:-UNDO_LIMIT]
            self._redo.clear()
        self._last = now
        self._next_label = ""

    def label(self, text: str) -> None:
        """Name the next change, for "Undo <text>"."""
        self._next_label = text

    @contextmanager
    def action(self, label: str):
        """Several changes that undo as one step (a merge, moving 4 items)."""
        self._group += 1
        try:
            yield
        finally:
            self._group -= 1
            if not self._group:
                self._next_label = label
                self._record()

    def can_undo(self) -> str:
        return self._undo[-1][0] if self._undo else ""

    def can_redo(self) -> str:
        return self._redo[-1][0] if self._redo else ""

    def undo(self) -> str:
        """Go back one step. Returns what was undone ("" if nothing)."""
        self._record()
        if not self._undo:
            return ""
        label, before = self._undo.pop()
        self._redo.append((label, self._last))
        self._restore(before)
        return label

    def redo(self) -> str:
        self._record()
        if not self._redo:
            return ""
        label, after = self._redo.pop()
        self._undo.append((label, self._last))
        self._restore(after)
        return label

    def _restore(self, content: tuple) -> None:
        tabs, items = content
        want_tabs = {r[0]: r for r in tabs}
        want_items = {r[0]: r for r in items}
        have_tabs = {r[0] for r in self.db.execute("SELECT id FROM tabs")}
        have_items = {r[0] for r in self.db.execute("SELECT id FROM items")}
        for iid in have_items - set(want_items):
            self.db.execute("DELETE FROM items WHERE id = ?", (iid,))
        for tid in have_tabs - set(want_tabs):
            self.db.execute("DELETE FROM items WHERE tab_id = ?", (tid,))
            self.db.execute("DELETE FROM tabs WHERE id = ?", (tid,))
        tset = ", ".join(f"{c} = ?" for c in UNDO_TAB_COLS)
        for tid, r in want_tabs.items():
            if tid in have_tabs:
                self.db.execute(f"UPDATE tabs SET {tset} WHERE id = ?", (*r[1:], tid))
            else:
                self.db.execute(f"INSERT INTO tabs (id, {', '.join(UNDO_TAB_COLS)}) VALUES "
                                f"({', '.join('?' * (len(UNDO_TAB_COLS) + 1))})", r)
        iset = ", ".join(f"{c} = ?" for c in UNDO_ITEM_COLS)
        for iid, r in want_items.items():
            if iid in have_items:
                self.db.execute(f"UPDATE items SET {iset} WHERE id = ?", (*r[1:], iid))
            else:
                self.db.execute(f"INSERT INTO items (id, {', '.join(UNDO_ITEM_COLS)}) VALUES "
                                f"({', '.join('?' * (len(UNDO_ITEM_COLS) + 1))})", r)
        self._restoring = True
        try:
            self._emit(None)
        finally:
            self._restoring = False
        self._last = self._content()

    # ---- tabs --------------------------------------------------------------
    @staticmethod
    def _tab(row: sqlite3.Row) -> Tab:
        return Tab(row["id"], row["name"], row["position"], bool(row["popped"]), row["geometry"],
                   row["kind"] or "list", row["color"] or "", bool(row["collapsed"]),
                   row["description"], bool(row["timer_on"]), row["time_limit"], bool(row["timer_running"]),
                   row["timer_started"], row["timer_finished"], row["current_item"], row["heartbeat"],
                   bool(row["alerted"]), row["categories"], bool(row["show_category"]),
                   row["client"], row["template"])

    def tabs(self) -> list[Tab]:
        return [self._tab(r) for r in self.db.execute("SELECT * FROM tabs ORDER BY position, id")]

    def tab(self, tab_id: int) -> Tab | None:
        r = self.db.execute("SELECT * FROM tabs WHERE id = ?", (tab_id,)).fetchone()
        return self._tab(r) if r else None

    def add_tab(self, name: str, kind: str = "list", color: str = "") -> Tab:
        tab_id = self._insert_tab(name, kind, color)
        self._emit(None)
        return self.tab(tab_id)

    def _insert_tab(self, name: str, kind: str = "list", color: str = "", description: str = "",
                    timer_on: bool = False, time_limit: int = 0, categories: list[str] | None = None,
                    show_category: bool = False, client: str = "", template: str = "") -> int:
        pos = self.db.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM tabs").fetchone()[0]
        kind = kind if kind in ("list", "checklist") else "list"
        cats = json.dumps(list(categories)) if categories else ""
        cur = self.db.execute("INSERT INTO tabs (name, position, kind, color, description, timer_on, time_limit,"
                              " categories, show_category, client, template) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                              (name or "List", pos, kind, color or "", description or "", int(bool(timer_on)),
                               int(time_limit or 0), cats, int(bool(show_category)), client or "", template or ""))
        return cur.lastrowid

    def _insert_tab_dict(self, tab: dict, default_name: str) -> int:
        cats = list(tab.get("categories") or [])
        for it in tab.get("items", []):           # a category used by a step is always in the list
            c = (it.get("category") or "").strip()
            if c and c not in cats:
                cats.append(c)
        return self._insert_tab(tab.get("name") or default_name, tab.get("kind", "list"), tab.get("color", ""),
                                tab.get("description", ""), tab.get("timer_on", False), tab.get("time_limit", 0),
                                cats, tab.get("show_category", bool(cats)), tab.get("client", ""),
                                tab.get("template", ""))

    def set_categories(self, tab_id: int, names: list[str], renamed: dict[str, str] | None = None) -> None:
        """Save a checklist's categories; steps using a renamed or removed category follow along."""
        clean: list[str] = []
        for n in names:
            n = n.strip()
            if n and n not in clean:
                clean.append(n)
        for old, new in (renamed or {}).items():
            self.db.execute("UPDATE items SET category = ? WHERE tab_id = ? AND category = ?", (new, tab_id, old))
        if clean:
            marks = ",".join("?" * len(clean))
            self.db.execute(f"UPDATE items SET category = '' WHERE tab_id = ? AND category != '' "
                            f"AND category NOT IN ({marks})", (tab_id, *clean))
        else:
            self.db.execute("UPDATE items SET category = '' WHERE tab_id = ?", (tab_id,))
        self.db.execute("UPDATE tabs SET categories = ? WHERE id = ?", (json.dumps(clean) if clean else "", tab_id))
        self._emit(tab_id)

    def add_categories(self, tab_id: int, names: list[str]) -> None:
        """Copy categories in from another checklist: add the missing ones, keep the rest."""
        tab = self.tab(tab_id)
        if tab is not None:
            self.set_categories(tab_id, tab.category_list + list(names))

    def delete_done(self, tab_id: int) -> int:
        """Clear checked items: delete every ticked item in a list. Returns how many."""
        cur = self.db.execute("DELETE FROM items WHERE tab_id = ? AND done = 1", (tab_id,))
        tab = self.tab(tab_id)
        if tab is not None and tab.current_item and self.item(tab.current_item) is None:
            self.db.execute("UPDATE tabs SET current_item = 0 WHERE id = ?", (tab_id,))
        self._emit(tab_id)
        return cur.rowcount

    def set_tab_kind(self, tab_id: int, kind: str) -> None:
        self.db.execute("UPDATE tabs SET kind = ? WHERE id = ?", (kind, tab_id))
        self._emit(None)

    def set_tab_color(self, tab_id: int, color: str) -> None:
        self.db.execute("UPDATE tabs SET color = ? WHERE id = ?", (color, tab_id))
        self._emit(None, dirty=False)

    def update_tab(self, tab_id: int, quiet: bool = False, dirty: bool = True, **fields: Any) -> Tab | None:
        unknown = set(fields) - TAB_FIELDS
        if unknown:
            raise ValueError(f"unknown tab fields: {unknown}")
        if not fields:
            return self.tab(tab_id)
        cols = ", ".join(f"{k} = ?" for k in fields)
        vals = [int(v) if isinstance(v, bool) else v for v in fields.values()]
        self.db.execute(f"UPDATE tabs SET {cols} WHERE id = ?", (*vals, tab_id))
        self._emit(None if {"name", "kind", "color"} & set(fields) else tab_id, quiet=quiet, dirty=dirty)
        return self.tab(tab_id)

    def set_tab_collapsed(self, tab_id: int, collapsed: bool) -> None:
        self.db.execute("UPDATE tabs SET collapsed = ? WHERE id = ?", (int(collapsed), tab_id))
        self._emit(None, quiet=True, dirty=False)

    def rename_tab(self, tab_id: int, name: str) -> None:
        self.db.execute("UPDATE tabs SET name = ? WHERE id = ?", (name, tab_id))
        self._emit(None)

    def delete_tab(self, tab_id: int) -> None:
        self.db.execute("DELETE FROM items WHERE tab_id = ?", (tab_id,))
        self.db.execute("DELETE FROM tabs WHERE id = ?", (tab_id,))
        self._emit(None)

    def reorder_tabs(self, ids: list[int]) -> None:
        for pos, tab_id in enumerate(ids):
            self.db.execute("UPDATE tabs SET position = ? WHERE id = ?", (pos, tab_id))
        self._emit(None, quiet=True)

    def set_tab_popped(self, tab_id: int, popped: bool) -> None:
        self.db.execute("UPDATE tabs SET popped = ? WHERE id = ?", (int(popped), tab_id))
        self._emit(None, quiet=True, dirty=False)

    def set_tab_geometry(self, tab_id: int, geometry: str) -> None:
        self.db.execute("UPDATE tabs SET geometry = ? WHERE id = ?", (geometry, tab_id))
        self._emit(None, quiet=True, dirty=False)

    # ---- items -------------------------------------------------------------
    @staticmethod
    def _item(r: sqlite3.Row) -> Item:
        return Item(r["id"], r["tab_id"], r["name"], r["due"], r["end_date"], r["priority"],
                    r["notes"], bool(r["reminder"]), bool(r["reminded"]), bool(r["done"]), r["created"],
                    r["remind_time"], r["position"], r["elapsed"], r["run_from"], r["started"],
                    r["finished"], r["time_limit"], bool(r["alerted"]), r["category"], r["link"],
                    bool(r["keep_timing"]))

    def items(self, tab_id: int) -> list[Item]:
        rows = self.db.execute("SELECT * FROM items WHERE tab_id = ? ORDER BY position, id", (tab_id,))
        return [self._item(r) for r in rows]

    def all_items(self) -> list[Item]:
        return [self._item(r) for r in self.db.execute("SELECT * FROM items ORDER BY id")]

    def item(self, item_id: int) -> Item | None:
        r = self.db.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
        return self._item(r) if r else None

    def add_item(self, tab_id: int, name: str, due: str = "", end: str = "", priority: int = 1,
                 notes: str = "", reminder: bool = False, done: bool = False,
                 remind_time: str = "", link: str = "", category: str = "", time_limit: int = 0,
                 top: bool = False, keep_timing: bool = False) -> Item:
        item_id = self._insert_item(tab_id, dict(name=name, due=due, end=end, priority=priority, notes=notes,
                                                 reminder=reminder, done=done, remind_time=remind_time,
                                                 link=link, category=category, time_limit=time_limit,
                                                 keep_timing=keep_timing), top=top)
        self._emit(tab_id)
        return self.item(item_id)

    def _insert_item(self, tab_id: int, it: dict, top: bool = False) -> int:
        due, end = it.get("due", "") or "", it.get("end", "") or ""
        if end and (not due or end <= due):
            end = ""
        sql = ("SELECT COALESCE(MIN(position), 1) - 1 FROM items WHERE tab_id = ?" if top
               else "SELECT COALESCE(MAX(position), 0) + 1 FROM items WHERE tab_id = ?")
        pos = self.db.execute(sql, (tab_id,)).fetchone()[0]
        cur = self.db.execute(
            "INSERT INTO items (tab_id, name, due, end_date, priority, notes, reminder, remind_time, done, created,"
            " position, time_limit, category, link, keep_timing)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (tab_id, it.get("name", ""), due, end, int(it.get("priority", 1)), it.get("notes", "") or "",
             int(bool(it.get("reminder"))), it.get("remind_time", "") or "", int(bool(it.get("done"))),
             dt.datetime.now().isoformat(timespec="seconds"), pos, int(it.get("time_limit", 0) or 0),
             it.get("category", "") or "", it.get("link", "") or "", int(bool(it.get("keep_timing")))))
        return cur.lastrowid

    def move_item(self, item_id: int, before_id: int | None) -> None:
        """Manual order: put item_id just before before_id (None = at the end)."""
        current = self.item(item_id)
        if current is None or item_id == before_id:
            return
        ids = [i.id for i in self.items(current.tab_id) if i.id != item_id]
        index = ids.index(before_id) if before_id in ids else len(ids)
        ids.insert(index, item_id)
        for pos, iid in enumerate(ids, start=1):
            self.db.execute("UPDATE items SET position = ? WHERE id = ?", (pos, iid))
        self._emit(current.tab_id)

    TIMER_RESET = dict(elapsed=0.0, run_from="", started="", finished="", alerted=0)

    def place_items(self, ids: list[int], tab_id: int, before_id: int | None = None, top: bool = False) -> None:
        """Put items (from any list) into tab_id as one block: just before before_id, or at the top or the
        bottom. Items coming from another list arrive with their step timer cleared."""
        moving = [i for i in (self.item(x) for x in ids) if i is not None]
        if not moving:
            return
        moving_ids = [i.id for i in moving]
        others = [i.id for i in self.items(tab_id) if i.id not in moving_ids]
        if before_id in others:
            at = others.index(before_id)
        else:
            at = 0 if top else len(others)
        order = others[:at] + moving_ids + others[at:]
        sources = {i.tab_id for i in moving}
        for it in moving:
            if it.tab_id != tab_id:
                self.db.execute("UPDATE items SET tab_id = ?, elapsed = 0, run_from = '', started = '', finished = '',"
                                " alerted = 0 WHERE id = ?", (tab_id, it.id))
        for pos, iid in enumerate(order, start=1):
            self.db.execute("UPDATE items SET position = ? WHERE id = ?", (pos, iid))
        for src in sources - {tab_id}:
            cur = self.tab(src)
            if cur is not None and cur.current_item in moving_ids:
                self.db.execute("UPDATE tabs SET current_item = 0 WHERE id = ?", (src,))
            self._emit(src)
        self._emit(tab_id)

    def copy_items(self, ids: list[int], tab_id: int, before_id: int | None = None, top: bool = False) -> list[int]:
        """Copies of items in tab_id (same name, dates, notes, link…, no timer), placed like place_items."""
        made = []
        for it in (self.item(x) for x in ids):
            if it is None:
                continue
            made.append(self._insert_item(tab_id, dict(
                name=it.name, due=it.due, end=it.end, priority=it.priority, notes=it.notes, reminder=it.reminder,
                remind_time=it.remind_time, done=it.done, link=it.link, category=it.category,
                time_limit=it.time_limit, keep_timing=it.keep_timing)))
        if made:
            self.place_items(made, tab_id, before_id, top)
        return made

    def reset_checklist(self, tab_id: int) -> int:
        cur = self.db.execute("UPDATE items SET done = 0 WHERE tab_id = ? AND done = 1", (tab_id,))
        self._emit(tab_id)
        return cur.rowcount

    def update_item(self, item_id: int, quiet: bool = False, **fields: Any) -> Item | None:
        unknown = set(fields) - ITEM_FIELDS
        if unknown:
            raise ValueError(f"unknown item fields: {unknown}")
        current = self.item(item_id)
        if current is None:
            return None
        if ({"due", "end", "reminder", "remind_time"} & set(fields)) and "reminded" not in fields:
            fields["reminded"] = False
        due = fields.get("due", current.due)
        end = fields.get("end", current.end)
        if end and (not due or end <= due):
            fields["end"] = ""
        cols, vals = [], []
        for key, value in fields.items():
            cols.append(f"{'end_date' if key == 'end' else key} = ?")
            vals.append(int(value) if isinstance(value, bool) else value)
        vals.append(item_id)
        self.db.execute(f"UPDATE items SET {', '.join(cols)} WHERE id = ?", vals)
        self._emit(current.tab_id, quiet=quiet)
        return self.item(item_id)

    def delete_item(self, item_id: int) -> None:
        current = self.item(item_id)
        if current is None:
            return
        self.db.execute("DELETE FROM items WHERE id = ?", (item_id,))
        self._emit(current.tab_id)

    # ---- settings ----------------------------------------------------------
    def get_setting(self, key: str, default: Any = None) -> Any:
        r = self.db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if r is None:
            return default
        try:
            return json.loads(r["value"])
        except json.JSONDecodeError:
            return default

    def set_setting(self, key: str, value: Any) -> None:
        self.db.execute("INSERT INTO settings (key, value) VALUES (?, ?)"
                        " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (key, json.dumps(value)))
        self.db.commit()

    # ---- whole-store operations (backup / restore) ---------------------------
    def snapshot(self) -> list[tuple[Tab, list[Item]]]:
        return [(t, self.items(t.id)) for t in self.tabs()]

    def replace_all(self, data: list[dict]) -> None:
        """data: [{"name": str, "items": [{name, due, end, priority, notes, reminder, remind_time, done}]}]"""
        self.db.execute("DELETE FROM items")
        self.db.execute("DELETE FROM tabs")
        for tab in data:
            tab_id = self._insert_tab_dict(tab, "List")
            for it in tab.get("items", []):
                self._insert_item(tab_id, it)
        self._emit(None)

    def add_lists(self, data: list[dict]) -> list[Tab]:
        """Add imported lists as new tabs after the existing ones."""
        made = []
        for tab in data:
            tab_id = self._insert_tab_dict(tab, "Imported")
            for it in tab.get("items", []):
                self._insert_item(tab_id, it)
            made.append(tab_id)
        self._emit(None)
        return [self.tab(t) for t in made]

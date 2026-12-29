import datetime as dt
from pathlib import Path

from docket import backup, importer, tour
from docket.parser import parse_day
from docket.store import Store
from docket.timer import TimerEngine

T0 = dt.datetime(2026, 12, 29, 9, 0, 0)


class Clock:
    t = T0

    def __call__(self):
        return self.t


def timed(keep=False):
    s = Store()
    clock = Clock()
    eng = TimerEngine(s, clock)
    t = s.add_tab("Map", kind="checklist")
    s.update_tab(t.id, timer_on=True)
    a = s.add_item(t.id, "Render", keep_timing=keep)
    b = s.add_item(t.id, "Publish")
    eng.start(t.id)
    return s, clock, eng, t, a, b


def test_lock_pauses_as_before():
    s, clock, eng, t, a, _ = timed()
    clock.t += dt.timedelta(minutes=5)
    assert [x.id for x in eng.pause_all()] == [t.id]
    clock.t += dt.timedelta(hours=2)
    assert eng.live_elapsed(s.item(a.id)) == 300


def test_setting_keeps_every_timer_running():
    s, clock, eng, t, a, _ = timed()
    assert eng.pause_all(keep_all=True) == []
    clock.t += dt.timedelta(hours=2)
    assert s.tab(t.id).timer_running and eng.live_elapsed(s.item(a.id)) == 7200


def test_one_step_keeps_timing_and_the_next_does_not():
    s, clock, eng, t, a, b = timed(keep=True)
    assert eng.pause_all() == []
    clock.t += dt.timedelta(hours=2)
    eng.set_done(a.id, True)
    assert s.item(a.id).elapsed == 7200
    clock.t += dt.timedelta(minutes=1)
    assert [x.id for x in eng.pause_all()] == [t.id]
    clock.t += dt.timedelta(hours=1)
    assert eng.live_elapsed(s.item(b.id)) == 60


def test_shutdown_still_pauses_at_the_last_heartbeat():
    s, clock, eng, t, a, _ = timed(keep=True)
    eng.heartbeat(T0 + dt.timedelta(minutes=10))
    clock.t += dt.timedelta(hours=8)
    assert [x.id for x in eng.recover()] == [t.id]
    assert s.item(a.id).elapsed == 600


def test_keep_timing_survives_reset_copy_undo_and_every_file_format():
    s, _, eng, t, a, _ = timed(keep=True)
    s.update_item(a.id, link="https://example.com", time_limit=600, category="Terrain", notes="n")
    eng.reset(t.id)
    assert s.item(a.id).keep_timing
    other = s.add_tab("Other", kind="checklist")
    assert s.item(s.copy_items([a.id], other.id)[0]).keep_timing
    s.update_item(a.id, keep_timing=False)
    s.undo()
    assert s.item(a.id).keep_timing
    tab, items = s.tab(t.id), s.items(t.id)
    for lists in (backup.parse(backup.render(s)), importer.parse_text(importer.export_list(tab, items), "x"),
                  importer.parse_text(importer.template_text(tab, items), "x")):
        first, second = lists[0]["items"][:2]
        assert first["name"] == "Render" and first["keep_timing"] and first["link"] == "https://example.com"
        assert first["time_limit"] == 600 and first["category"] == "Terrain"
        assert not second.get("keep_timing")
    s.replace_all(backup.parse(backup.render(s)))
    assert [i.keep_timing for i in s.items(s.tabs()[0].id)] == [True, False]


def test_older_database_gets_the_new_column(tmp_path):
    path = tmp_path / "docket.db"
    s = Store(path)
    t = s.add_tab("A")
    s.add_item(t.id, "Old")
    s.db.execute("ALTER TABLE items DROP COLUMN keep_timing")
    s.db.commit()
    s.db.close()
    again = Store(path)
    assert [(i.name, i.keep_timing) for i in again.items(t.id)] == [("Old", False)]


def test_typed_dates():
    today = dt.date(2026, 12, 29)                                   # a Tuesday
    assert parse_day("fri", today) == dt.date(2027, 1, 1)
    assert parse_day("tomorrow", today) == dt.date(2026, 12, 30)
    assert parse_day("Dec 5", today) == dt.date(2026, 12, 5)
    assert parse_day("12/5", today) == dt.date(2026, 12, 5)
    assert parse_day("1/5", today) == dt.date(2027, 1, 5)
    assert parse_day("2026-12-05", today) == dt.date(2026, 12, 5)
    assert parse_day("next week", today) == dt.date(2027, 1, 4)
    assert parse_day("4", today, ref=dt.date(2026, 12, 30)) == dt.date(2027, 1, 4)
    assert parse_day("", today) is None and parse_day("banana", today) is None


def test_example_file_matches_the_code():
    folder = Path(__file__).resolve().parents[1] / "examples"
    assert (folder / "Docket import example.txt").read_text(encoding="utf-8") == importer.TEMPLATE_TXT


def test_whats_new():
    assert [x.key for x in tour.whats_new_steps("1.6.0", "basic")] == ["intro", "tabs"]
    assert [x.key for x in tour.whats_new_steps("1.6.0", "pro")] == ["intro", "tabs", "timer"]
    assert "drop-down" in tour.whats_new_steps("1.6.0", "basic")[0].text

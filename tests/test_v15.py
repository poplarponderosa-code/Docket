from docket.geometry import nearest_pill_count
from docket.store import Store, describe_change


def test_wrapping_pill_goes_straight_from_3_to_1():
    # top item 42 px, next two items' lines 30 and 50 px: fits are 42, 78 and 128
    assert nearest_pill_count(45, 42, [30, 50]) == 1
    assert nearest_pill_count(80, 42, [30, 50]) == 2
    assert nearest_pill_count(200, 42, [30, 50]) == 3
    assert nearest_pill_count(30, 42, [30, 50]) == 1
    assert nearest_pill_count(200, 42, [30]) == 2          # only two items in the list
    assert nearest_pill_count(200, 42, []) == 1


def test_undo_redo_and_labels():
    s = Store()
    t = s.add_tab("A")
    a = s.add_item(t.id, "Milk")
    s.update_item(a.id, done=True)
    assert s.can_undo() == "tick “Milk”"
    assert s.undo() == "tick “Milk”" and not s.item(a.id).done
    assert s.redo() == "tick “Milk”" and s.item(a.id).done
    s.delete_tab(t.id)
    assert s.undo().startswith("delete list") and [i.name for i in s.items(t.id)] == ["Milk"]


def test_new_change_clears_redo_and_limit():
    s = Store()
    t = s.add_tab("A")
    for n in range(60):
        s.add_item(t.id, f"i{n}")
    assert len(s._undo) == 50
    s.undo()
    assert s.can_redo()
    s.add_item(t.id, "new")
    assert not s.can_redo()


def test_timer_and_reminder_changes_are_not_undo_steps():
    s = Store()
    t = s.add_tab("A", "checklist")
    a = s.add_item(t.id, "Step")
    before = len(s._undo)
    s.update_item(a.id, quiet=True, run_from="2026-11-28T10:00:00.000", started="2026-11-28T10:00:00")
    s.update_item(a.id, reminded=True)
    s.update_tab(t.id, quiet=True, dirty=False, heartbeat="x")
    assert len(s._undo) == before


def test_action_groups_and_place_items():
    s = Store()
    a, b = s.add_tab("A"), s.add_tab("B", "checklist")
    x = [s.add_item(a.id, n).id for n in "pqr"]
    y = s.add_item(b.id, "u").id
    s.update_item(x[1], elapsed=30.0, started="2026-11-28T10:00:00")
    with s.action("move 2 items"):
        s.place_items([x[1], x[2]], b.id, before_id=y)
    assert [i.name for i in s.items(b.id)] == ["q", "r", "u"]
    assert s.item(x[1]).elapsed == 0 and not s.item(x[1]).started       # timer cleared on the move
    assert s.can_undo() == "move 2 items"
    s.undo()
    assert [i.name for i in s.items(a.id)] == ["p", "q", "r"] and [i.name for i in s.items(b.id)] == ["u"]
    s.copy_items([x[0]], b.id, top=True)
    assert [i.name for i in s.items(b.id)] == ["p", "u"] and len(s.items(a.id)) == 3


def test_describe_change():
    s = Store()
    t = s.add_tab("A")
    before = s._content()
    s.add_item(t.id, "a"); s.add_item(t.id, "b")
    assert describe_change(before, s._content()) == "add 2 items"


def test_whats_new():
    from docket import tour
    basic = [s.key for s in tour.whats_new_steps("1.5.0", "basic")]
    adv = [s.key for s in tour.whats_new_steps("1.5.0", "advanced")]
    assert basic == ["intro", "items", "tabs", "pill"] and adv == ["intro", "items", "tabs", "select", "pill"]
    seen = {"setup_done": True, "tour_done": True, "whats_new_seen": ""}
    assert tour.should_offer_whats_new(seen, "1.5.0")
    assert not tour.should_offer_whats_new({**seen, "whats_new_seen": "1.5.0"}, "1.5.0")
    assert not tour.should_offer_whats_new({**seen, "tour_done": False}, "1.5.0")
    assert tour.whats_new_steps("9.9.9", "pro") == []


def test_dragged_height_comes_from_the_mouse():
    from docket.geometry import dragged_height
    assert dragged_height(100, 500, 442, 2) == 42           # bottom edge, dragged up 58 px
    assert dragged_height(42, 500, 558, 0) == 100
    assert dragged_height(100, 400, 458, 98) == 42          # top edge, dragged down
    assert dragged_height(100, 450, 450, 50) is None        # a side edge: only the width changes
    assert nearest_pill_count(42, 42, [26, 26]) == 1
    assert nearest_pill_count(74, 42, [26, 26]) == 2

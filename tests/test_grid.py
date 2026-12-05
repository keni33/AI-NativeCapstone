"""The colour rule: free (green) / scheduled (yellow) / full (red, blinking)."""
from app.core.grid import CellState, build_grid, classify, week_stats
from app.core.models import Placement, Slot


def test_colour_rule_and_the_90_percent_boundary():
    assert classify(0, 100) is CellState.FREE
    assert classify(89, 100) is CellState.SCHEDULED
    assert classify(90, 100) is CellState.FULL          # boundary: exactly 90% counts as full
    assert classify(100, 100) is CellState.FULL


def test_grid_shape_and_states(tiny, empty):
    empty.place(("C1", 0), Placement("H1", Slot(0, 0)))   # 25/100 -> scheduled
    rows = build_grid(tiny, empty, day=0)
    assert len(rows) == 2 and all(len(r.cells) == 2 for r in rows)
    big = next(r for r in rows if r.hall.id == "H1")
    assert big.cells[0].state is CellState.SCHEDULED and big.cells[0].course_id == "C1"
    assert big.cells[1].state is CellState.FREE
    small = next(r for r in rows if r.hall.id == "H2")
    assert all(c.state is CellState.FREE for c in small.cells)


def test_a_nearly_full_hall_is_red(tiny, empty):
    empty.place(("C1", 0), Placement("H2", Slot(0, 0)))   # 25 students in 30 seats = 83% -> yellow
    assert build_grid(tiny, empty, 0)[1].cells[0].state is CellState.SCHEDULED
    tiny.courses["C1"] = tiny.courses["C1"].__class__("C1", "Maths", "T1", 29, 1)   # 29/30 = 97%
    assert build_grid(tiny, empty, 0)[1].cells[0].state is CellState.FULL


def test_week_stats(tiny, empty):
    empty.place(("C1", 0), Placement("H1", Slot(0, 0)))
    s = week_stats(tiny, empty)
    assert (s["total"], s["placed"], s["unplaced"]) == (2, 1, 1)

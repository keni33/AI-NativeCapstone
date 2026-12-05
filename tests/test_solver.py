"""Core flow: the solver must never output a clash, must be repeatable, and must explain failures."""
from app.core.constraints import validate_schedule
from app.core.loader import DATA_DIR, load_problem
from app.core.models import Course, Hall, Placement, Problem, Slot, Teacher
from app.core.schedule import Schedule
from app.core.solver import solve


def test_sample_data_gives_a_clash_free_timetable():
    problem = load_problem(DATA_DIR)
    result = solve(problem)
    assert validate_schedule(problem, result.schedule) == []          # independent check
    assert len(result.schedule.placements) == len(problem.sessions()) - 1


def test_sample_conflict_is_the_impossible_course():
    result = solve(load_problem(DATA_DIR))
    assert [c.session[0] for c in result.conflicts] == ["C10"]        # Bello works only 2 days
    assert any("not available" in r for r in result.conflicts[0].reasons)
    assert not result.exhausted                                        # pruning avoided a huge search


def test_solver_is_deterministic():
    a = solve(load_problem(DATA_DIR)).schedule.placements
    b = solve(load_problem(DATA_DIR)).schedule.placements
    assert a == b


def test_manual_bookings_are_kept(tiny):
    base = Schedule(tiny)
    base.place(("C1", 0), Placement("H1", Slot(1, 1), pinned=True))
    result = solve(tiny, base=base)
    assert result.schedule.placements[("C1", 0)] == Placement("H1", Slot(1, 1), pinned=True)
    assert validate_schedule(tiny, result.schedule) == []


def test_unpinned_bookings_are_re_solved(tiny):
    base = Schedule(tiny)
    base.place(("C1", 0), Placement("H1", Slot(1, 1), pinned=False))  # auto booking: may move
    result = solve(tiny, base=base)
    assert result.schedule.placements[("C1", 0)].hall_id == "H2"       # best-fit hall (30 seats) wins


def test_pigeonhole_forces_backtracking_then_reports_one_conflict():
    """3 courses, 2 slots, 1 hall: impossible, but only provably so by searching and undoing."""
    slots = frozenset({Slot(0, 0), Slot(0, 1)})
    problem = Problem(
        teachers={f"T{i}": Teacher(f"T{i}", f"T{i}", slots) for i in range(3)},
        halls={"H": Hall("H", "Hall", 50)},
        courses={f"C{i}": Course(f"C{i}", f"Course{i}", f"T{i}", 10, 1) for i in range(3)},
        day_names=["Mon"], period_labels=["08:00", "09:00"])
    result = solve(problem)
    assert len(result.conflicts) == 1
    assert len(result.schedule.placements) == 2
    assert result.steps > 3                                            # it really did explore and undo
    assert validate_schedule(problem, result.schedule) == []


def test_step_budget_falls_back_to_greedy_but_stays_valid():
    problem = load_problem(DATA_DIR)
    result = solve(problem, max_steps=1)
    assert result.exhausted
    assert validate_schedule(problem, result.schedule) == []           # never an invalid timetable

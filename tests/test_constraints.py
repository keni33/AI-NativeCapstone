"""Each rule is tested ALONE on a tiny world, so a failure points at exactly one rule."""
from dataclasses import replace

from app.core.constraints import find_violations, validate_schedule
from app.core.models import Course, Placement, Slot
from app.core.schedule import Schedule


def codes(problem, schedule, key, hall, slot):
    return [v.code for v in find_violations(problem, schedule, key, hall, slot)]


def test_teacher_unavailable(tiny, empty):
    tiny.teachers["T1"] = replace(tiny.teachers["T1"], available=frozenset({Slot(0, 0)}))
    assert codes(tiny, empty, ("C1", 0), "H1", Slot(1, 1)) == ["teacher_unavailable"]
    assert codes(tiny, empty, ("C1", 0), "H1", Slot(0, 0)) == []


def test_teacher_cannot_be_in_two_places(tiny, empty):
    tiny.courses["C3"] = Course("C3", "Chemistry", "T1", 10, 1)     # same teacher as C1
    empty.place(("C1", 0), Placement("H1", Slot(0, 0)))
    violations = find_violations(tiny, empty, ("C3", 0), "H2", Slot(0, 0))
    assert [v.code for v in violations] == ["teacher_busy"]
    assert violations[0].blocker == ("C1", 0)                        # tells us WHO is in the way


def test_room_cannot_hold_two_classes(tiny, empty):
    tiny.courses["C3"] = Course("C3", "Chemistry", "T2", 10, 1)     # different teacher, same hall
    empty.place(("C1", 0), Placement("H1", Slot(0, 0)))
    assert codes(tiny, empty, ("C3", 0), "H1", Slot(0, 0)) == ["room_busy"]


def test_room_too_small_but_exact_fit_is_allowed(tiny, empty):
    assert codes(tiny, empty, ("C2", 0), "H2", Slot(0, 0)) == ["room_too_small"]   # 80 into 30
    tiny.courses["C3"] = Course("C3", "Exact", "T1", 30, 1)
    assert codes(tiny, empty, ("C3", 0), "H2", Slot(0, 0)) == []                    # boundary: 30 == 30


def test_course_meets_once_per_day(tiny, empty):
    tiny.courses["C1"] = Course("C1", "Maths", "T1", 25, 2)
    empty.place(("C1", 0), Placement("H1", Slot(0, 0)))
    assert codes(tiny, empty, ("C1", 1), "H2", Slot(0, 1)) == ["course_same_day"]
    assert codes(tiny, empty, ("C1", 1), "H2", Slot(1, 0)) == []


def test_a_session_never_clashes_with_itself(tiny, empty):
    empty.place(("C1", 0), Placement("H1", Slot(0, 0)))
    assert codes(tiny, empty, ("C1", 0), "H1", Slot(0, 0)) == []


def test_validator_catches_a_clash_the_solver_never_made(tiny):
    """validate_schedule is the independent safety net, so prove it can actually fail."""
    tiny.courses["C3"] = Course("C3", "Chemistry", "T1", 10, 1)
    bad = Schedule(tiny)
    bad.place(("C1", 0), Placement("H1", Slot(0, 0)))
    bad.place(("C3", 0), Placement("H2", Slot(0, 0)))                # same teacher, same time
    assert any("already teaching" in p for p in validate_schedule(tiny, bad))

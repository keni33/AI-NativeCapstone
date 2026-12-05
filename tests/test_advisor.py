"""Repair advisor: proposes the smallest change, and VERIFIES before applying."""
import pytest
from dataclasses import replace

from app.core.advisor import RuleBasedAdvisor, apply_suggestion
from app.core.constraints import validate_schedule
from app.core.models import Placement, Slot
from app.core.schedule import Schedule


def stuck_world(tiny, pinned=False):
    """C2 (80 students) fits only the Big hall, and its teacher only works Mon 08:00.
    C1 (25 students) is already sitting in Big at that exact time."""
    tiny.teachers["T2"] = replace(tiny.teachers["T2"], available=frozenset({Slot(0, 0)}))
    schedule = Schedule(tiny)
    schedule.place(("C1", 0), Placement("H1", Slot(0, 0), pinned=pinned))
    return schedule


def test_advisor_offers_both_kinds_and_prefers_fewer_changes(tiny):
    schedule = stuck_world(tiny)
    found = RuleBasedAdvisor().suggest(tiny, schedule, ("C2", 0), limit=50)
    kinds = [s.kind for s in found]
    assert "extend_availability" in kinds and "move_blocker" in kinds
    assert found[0].kind == "extend_availability" and found[0].changes == 1   # smallest change first


def test_move_blocker_relocates_the_small_class_to_the_small_hall(tiny):
    schedule = stuck_world(tiny)
    move = next(s for s in RuleBasedAdvisor().suggest(tiny, schedule, ("C2", 0), limit=50)
                if s.kind == "move_blocker")
    assert move.blocker == ("C1", 0) and move.blocker_hall_id == "H2" and move.changes == 2
    apply_suggestion(tiny, schedule, move)
    assert validate_schedule(tiny, schedule) == []
    assert schedule.placements[("C2", 0)].hall_id == "H1"


def test_manual_bookings_are_never_moved(tiny):
    schedule = stuck_world(tiny, pinned=True)
    found = RuleBasedAdvisor().suggest(tiny, schedule, ("C2", 0), limit=50)
    assert all(s.kind != "move_blocker" for s in found)


def test_extend_availability_applies_and_stays_valid(tiny):
    schedule = stuck_world(tiny)
    extend = next(s for s in RuleBasedAdvisor().suggest(tiny, schedule, ("C2", 0), limit=50)
                  if s.kind == "extend_availability")
    apply_suggestion(tiny, schedule, extend)
    assert extend.slot in tiny.teachers["T2"].available
    assert validate_schedule(tiny, schedule) == []


def test_stale_suggestion_is_rejected_and_changes_nothing(tiny):
    """PROPOSE then VERIFY: if the world changed since the proposal, apply must refuse."""
    schedule = stuck_world(tiny)
    move = next(s for s in RuleBasedAdvisor().suggest(tiny, schedule, ("C2", 0), limit=50)
                if s.kind == "move_blocker")
    schedule.place(("C1", 0), Placement("H1", Slot(0, 0), pinned=True))   # a human pins it meanwhile
    before = dict(schedule.placements)
    with pytest.raises(ValueError):
        apply_suggestion(tiny, schedule, move)
    assert schedule.placements == before


def test_suggestion_survives_a_form_round_trip(tiny):
    from app.core.advisor import Suggestion
    schedule = stuck_world(tiny)
    s = RuleBasedAdvisor().suggest(tiny, schedule, ("C2", 0), limit=50)[-1]
    again = Suggestion.from_fields(s.to_fields())
    assert (again.kind, again.session, again.hall_id, again.slot) == (s.kind, s.session, s.hall_id, s.slot)

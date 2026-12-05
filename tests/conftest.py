"""Shared fixtures. `tiny` is a hand-made 2-day x 2-period world small enough to reason about."""
import pytest

from app.core.models import Course, Hall, Problem, Slot, Teacher
from app.core.schedule import Schedule


@pytest.fixture
def tiny() -> Problem:
    every_slot = frozenset(Slot(d, p) for d in range(2) for p in range(2))
    return Problem(
        teachers={"T1": Teacher("T1", "Ada", every_slot), "T2": Teacher("T2", "Bayo", every_slot)},
        halls={"H1": Hall("H1", "Big", 100), "H2": Hall("H2", "Small", 30)},
        courses={"C1": Course("C1", "Maths", "T1", 25, 1),
                 "C2": Course("C2", "Physics", "T2", 80, 1)},
        day_names=["Mon", "Tue"], period_labels=["08:00", "09:00"])


@pytest.fixture
def empty(tiny) -> Schedule:
    return Schedule(tiny)

"""
models.py - the plain data shapes the whole app talks about.

WHY dataclasses: they give us typed, self-documenting records with almost no code.
Most are `frozen=True` (immutable) so a Teacher or Hall can never be changed behind
the solver's back - to "change" one we build a new copy. Immutability is what makes
backtracking safe: undoing a move can't leave half-edited objects lying around.

Analogy: these are the "forms" the school office fills in. The solver never edits a
form, it only reads them and writes bookings on a separate sheet (the Schedule).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import NamedTuple

DEFAULT_DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri"]
DEFAULT_PERIODS = ["08:00", "09:00", "10:00", "11:00", "12:00", "13:00", "14:00", "15:00"]


class Slot(NamedTuple):
    """One cell of the week: (day index, period index), both 0-based.
    A NamedTuple is hashable (usable as a dict key) and sorts day-first, period-second."""
    day: int
    period: int


# A course meets several times a week, so we schedule *sessions*, not courses.
# A session is identified by (course_id, session_number) e.g. ("C1", 0), ("C1", 1).
SessionKey = tuple


@dataclass(frozen=True)
class Teacher:
    id: str
    name: str
    available: frozenset  # frozenset[Slot] - every slot this teacher may teach in


@dataclass(frozen=True)
class Hall:
    id: str
    name: str
    capacity: int

@dataclass(frozen=True)
class Course:
    id: str
    name: str
    teacher_id: str
    size: int               # number of students (the "attendees")
    sessions_per_week: int
    one_off: bool = False   # True = made by a one-off booking from the seat map (not a timetabled class)

@dataclass(frozen=True)
class Placement:
    """Where one session has been put."""
    hall_id: str
    slot: Slot
    pinned: bool = False    # True = booked by a human; the auto-solver must never move it


@dataclass
class Problem:
    """Everything the solver is given: the inputs, plus the shape of the week."""
    teachers: dict
    halls: dict
    courses: dict
    day_names: list = field(default_factory=lambda: list(DEFAULT_DAYS))
    period_labels: list = field(default_factory=lambda: list(DEFAULT_PERIODS))

    @property
    def n_days(self) -> int:
        return len(self.day_names)

    @property
    def n_periods(self) -> int:
        return len(self.period_labels)

    def all_slots(self) -> list:
        return [Slot(d, p) for d in range(self.n_days) for p in range(self.n_periods)]

    def sessions(self) -> list:
        """Every session that must be scheduled, in a stable order."""
        return [(c.id, i) for c in self.courses.values() for i in range(c.sessions_per_week)]

    def slot_label(self, slot: Slot) -> str:
        return f"{self.day_names[slot.day]} {self.period_labels[slot.period]}"

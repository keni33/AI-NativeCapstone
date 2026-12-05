"""
schedule.py - the "booking sheet": which session sits in which hall at which slot.

KEY IDEA: besides the main dict we keep three small INDEXES (hash maps) so every
clash question is answered in O(1) instead of scanning all bookings:
    "is this hall busy then?"                 -> _room
    "is this teacher busy then?"              -> _teacher
    "does this course already meet that day?" -> _course_day
Analogy: a hotel keeps the big reservation book AND a per-room key board. Looking at
the key board is instant; flipping through the whole book is not.
The solver asks these questions thousands of times, so the indexes matter.
"""
from __future__ import annotations

from .models import Placement, Problem, SessionKey, Slot


class Schedule:
    def __init__(self, problem: Problem):
        self.problem = problem
        self.placements: dict = {}      # SessionKey -> Placement
        self._room: dict = {}           # (hall_id, Slot)     -> SessionKey
        self._teacher: dict = {}        # (teacher_id, Slot)  -> SessionKey
        self._course_day: dict = {}     # (course_id, day)    -> SessionKey

    # ---- writing ----
    def place(self, key: SessionKey, placement: Placement) -> None:
        """Put a session on the sheet. Placing an already-placed session MOVES it.
        NOTE: place() does not check rules - callers must validate first
        (see constraints.find_violations). Keeping the two jobs apart keeps both simple."""
        if key in self.placements:
            self.remove(key)
        teacher_id = self.problem.courses[key[0]].teacher_id
        self.placements[key] = placement
        self._room[(placement.hall_id, placement.slot)] = key
        self._teacher[(teacher_id, placement.slot)] = key
        self._course_day[(key[0], placement.slot.day)] = key

    def remove(self, key: SessionKey) -> None:
        """Undo a placement (this is the 'backtrack' step of the solver)."""
        placement = self.placements.pop(key, None)
        if placement is None:
            return
        teacher_id = self.problem.courses[key[0]].teacher_id
        # Only delete an index entry if it still points at *this* session.
        for index, index_key in (
            (self._room, (placement.hall_id, placement.slot)),
            (self._teacher, (teacher_id, placement.slot)),
            (self._course_day, (key[0], placement.slot.day)),
        ):
            if index.get(index_key) == key:
                del index[index_key]

    # ---- reading (all O(1)) ----
    def room_occupant(self, hall_id: str, slot: Slot):
        return self._room.get((hall_id, slot))

    def teacher_occupant(self, teacher_id: str, slot: Slot):
        return self._teacher.get((teacher_id, slot))

    def course_on_day(self, course_id: str, day: int):
        return self._course_day.get((course_id, day))

    def teacher_sessions_on_day(self, teacher_id: str, day: int) -> int:
        """Workload measure used by the repair advisor to prefer lighter days."""
        return sum(
            1 for p in range(self.problem.n_periods)
            if (teacher_id, Slot(day, p)) in self._teacher
        )

    # ---- copying ----
    def copy(self) -> "Schedule":
        clone = Schedule(self.problem)
        clone.load_from(self)
        return clone

    def load_from(self, other: "Schedule") -> None:
        """Make this schedule an exact copy of `other` (dict copies are cheap)."""
        self.placements = dict(other.placements)
        self._room = dict(other._room)
        self._teacher = dict(other._teacher)
        self._course_day = dict(other._course_day)

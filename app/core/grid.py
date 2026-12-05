"""
grid.py - turns the schedule into the colour-coded "seat map" the UI draws.

THE COLOUR RULE (like an airline seat map, but for hall time-blocks):
    GREEN  (free)       nothing booked in that hall at that time
    YELLOW (scheduled)  a class is booked and the hall still has breathing room
    RED    (full)       a class is booked AND fills the hall to FULL_THRESHOLD of its seats
                        or more (default 90%). The UI makes red blocks blink.
This is a pure function of the data - no web code - so it is easy to test.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional

from .models import Hall, Problem, SessionKey, Slot
from .schedule import Schedule

FULL_THRESHOLD = 0.90


class CellState(str, Enum):
    FREE = "free"
    SCHEDULED = "scheduled"
    FULL = "full"


STATE_LABELS = {CellState.FREE: "Free", CellState.SCHEDULED: "Booked", CellState.FULL: "Full"}


def classify(attendees: int, capacity: int) -> CellState:
    """attendees == 0 means nobody is booked. Otherwise compare seats filled to capacity."""
    if attendees <= 0:
        return CellState.FREE
    if capacity > 0 and attendees / capacity >= FULL_THRESHOLD:
        return CellState.FULL
    return CellState.SCHEDULED


@dataclass
class Cell:
    hall: Hall
    slot: Slot
    state: CellState
    key: Optional[SessionKey] = None
    course_id: Optional[str] = None
    course_name: Optional[str] = None
    teacher_name: Optional[str] = None
    attendees: int = 0
    pinned: bool = False

    @property
    def capacity(self) -> int:
        return self.hall.capacity

    @property
    def session_no(self):
        return self.key[1] if self.key else None

    @property
    def label(self) -> str:
        return STATE_LABELS[self.state]


@dataclass
class GridRow:
    hall: Hall
    cells: list


def build_grid(problem: Problem, schedule: Schedule, day: int) -> list:
    """One row per hall, one cell per period, for a single day."""
    rows = []
    for hall in sorted(problem.halls.values(), key=lambda h: (-h.capacity, h.id)):
        cells = []
        for period in range(problem.n_periods):
            slot = Slot(day, period)
            key = schedule.room_occupant(hall.id, slot)            # O(1) lookup
            if key is None:
                cells.append(Cell(hall, slot, CellState.FREE))
                continue
            course = problem.courses[key[0]]
            cells.append(Cell(
                hall, slot, classify(course.size, hall.capacity), key=key,
                course_id=course.id, course_name=course.name,
                teacher_name=problem.teachers[course.teacher_id].name,
                attendees=course.size, pinned=schedule.placements[key].pinned))
        rows.append(GridRow(hall, cells))
    return rows


def week_stats(problem: Problem, schedule: Schedule) -> dict:
    total = len(problem.sessions())
    placed = len(schedule.placements)
    blocks = len(problem.halls) * len(problem.all_slots())
    full = sum(1 for k, p in schedule.placements.items()
               if classify(problem.courses[k[0]].size, problem.halls[p.hall_id].capacity) is CellState.FULL)
    return {"total": total, "placed": placed, "unplaced": total - placed,
            "utilisation": round(100 * placed / blocks) if blocks else 0, "full_blocks": full}

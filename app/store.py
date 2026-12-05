"""
store.py - the app's in-memory "state box": inputs + current schedule + solver stats.

WHY a Store class (and not module-level globals): routes receive it through FastAPI's
dependency injection (Depends), so tests can hand the app a fresh Store and never leak
state between tests. Every method returns (ok, message) so the web layer can flash the
message without knowing any rules itself - all rules live in app/core.

Trade-off (explained in the README): state lives in memory, so a server restart returns to
the sample data. That keeps the project light; swapping in SQLite later only touches this file.
"""
from __future__ import annotations

from dataclasses import replace
from typing import Callable

from .core.advisor import Suggestion, apply_suggestion
from .core.constraints import find_violations
from .core.loader import DATA_DIR, availability_slots, load_problem
from .core.models import Course, Hall, Placement, Problem, Slot, Teacher
from .core.schedule import Schedule
from .core.solver import SolveResult, explain, solve


def _next_id(prefix: str, existing) -> str:
    """H1, H2, ... -> next unused number (never reuses an id of a deleted item)."""
    numbers = [int(i[len(prefix):]) for i in existing if i.startswith(prefix) and i[len(prefix):].isdigit()]
    return f"{prefix}{max(numbers, default=0) + 1}"


class Store:
    def __init__(self, factory: Callable[[], Problem]):
        self._factory = factory          # how to build a fresh Problem (used by reset)
        self.reset()

    @classmethod
    def from_sample(cls) -> "Store":
        return cls(lambda: load_problem(DATA_DIR))

    def reset(self) -> None:
        self.problem: Problem = self._factory()
        self.schedule = Schedule(self.problem)
        self.solved = False
        self.last_result: SolveResult | None = None

    # ------------------------------------------------------------------ scheduling
    def remaining_sessions(self, course_id: str) -> int:
        course = self.problem.courses[course_id]
        return course.sessions_per_week - sum(1 for k in self.schedule.placements if k[0] == course_id)

    def _next_free_session(self, course_id: str):
        for n in range(self.problem.courses[course_id].sessions_per_week):
            if (course_id, n) not in self.schedule.placements:
                return (course_id, n)
        return None

    def book(self, course_id: str, hall_id: str, day: int, period: int):
        """Manual booking from the seat map. Uses the SAME rules as the solver."""
        p = self.problem
        if course_id not in p.courses or hall_id not in p.halls:
            return False, "Unknown course or hall."
        if not (0 <= day < p.n_days and 0 <= period < p.n_periods):
            return False, "That time block is outside the week."
        key = self._next_free_session(course_id)
        if key is None:
            return False, f"Cannot book: every session of {p.courses[course_id].name} is already scheduled."
        slot = Slot(day, period)
        violations = find_violations(p, self.schedule, key, hall_id, slot)
        if violations:
            return False, "Cannot book: " + "; ".join(v.message for v in violations) + "."
        self.schedule.place(key, Placement(hall_id, slot, pinned=True))
        return True, (f"Booked {p.courses[course_id].name} in {p.halls[hall_id].name} "
                      f"on {p.slot_label(slot)}.")

    def cancel(self, course_id: str, session_no: int):
        key = (course_id, session_no)
        if key not in self.schedule.placements:
            return False, "That booking no longer exists."
        self.schedule.remove(key)
        return True, f"Cancelled {self.problem.courses[course_id].name} (session {session_no + 1})."

    def solve(self):
        """Auto-schedule everything around the manual (pinned) bookings."""
        self.last_result = solve(self.problem, base=self.schedule)
        self.schedule = self.last_result.schedule
        self.solved = True
        r = self.last_result
        msg = f"Scheduled {len(self.schedule.placements)} of {len(self.problem.sessions())} sessions."
        if r.conflicts:
            msg += f" {len(r.conflicts)} could not be placed - see Conflicts."
        return True, msg

    def conflicts(self) -> list:
        """Live conflict report: every session still off the timetable, with reasons.
        Empty until the solver has run once (before that, 'unscheduled' is not a conflict)."""
        if not self.solved:
            return []
        placed = self.schedule.placements
        return [explain(self.problem, self.schedule, k) for k in sorted(self.problem.sessions())
                if k not in placed]

    def apply_repair(self, suggestion: Suggestion):
        try:
            apply_suggestion(self.problem, self.schedule, suggestion)
        except ValueError as err:
            return False, str(err)
        return True, "Repair applied and verified against every rule."

    # ------------------------------------------------------------------ inputs
    def add_hall(self, name: str, capacity: int):
        name = name.strip()
        if not name or capacity <= 0:
            return False, "A hall needs a name and a capacity above zero."
        hid = _next_id("H", self.problem.halls)
        self.problem.halls[hid] = Hall(hid, name, capacity)
        return True, f"Added hall {name}."

    def add_teacher(self, name: str, days: list, first_period: int, last_period: int):
        name = name.strip()
        if not name:
            return False, "A teacher needs a name."
        try:
            slots = availability_slots(days, first_period, last_period,
                                       self.problem.day_names, self.problem.n_periods)
        except ValueError as err:
            return False, str(err)
        tid = _next_id("T", self.problem.teachers)
        self.problem.teachers[tid] = Teacher(tid, name, slots)
        return True, f"Added teacher {name}."

    def add_course(self, name: str, teacher_id: str, size: int, sessions: int):
        p = self.problem
        if not name.strip() or teacher_id not in p.teachers:
            return False, "A course needs a name and an existing teacher."
        if size <= 0 or not (1 <= sessions <= p.n_days):
            return False, f"Size must be positive and sessions must be 1-{p.n_days} (a course meets once a day)."
        cid = _next_id("C", p.courses)
        p.courses[cid] = Course(cid, name.strip(), teacher_id, size, sessions)
        return True, f"Added course {name.strip()}."

    def delete(self, kind: str, item_id: str):
        p = self.problem
        if kind == "hall" and item_id in p.halls:
            for k in [k for k, pl in self.schedule.placements.items() if pl.hall_id == item_id]:
                self.schedule.remove(k)               # free its bookings first
            del p.halls[item_id]
            return True, "Hall deleted (its bookings were removed)."
        if kind == "course" and item_id in p.courses:
            for k in [k for k in self.schedule.placements if k[0] == item_id]:
                self.schedule.remove(k)
            del p.courses[item_id]
            return True, "Course deleted."
        if kind == "teacher" and item_id in p.teachers:
            if any(c.teacher_id == item_id for c in p.courses.values()):
                return False, "Cannot delete a teacher who still has courses. Delete or reassign those first."
            del p.teachers[item_id]
            return True, "Teacher deleted."
        return False, "Nothing to delete."

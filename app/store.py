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

NEW = "__new__"   # form value meaning "create a new one" (new booking / new staff member)


def _next_id(prefix: str, existing) -> str:
    """H1, H2, ... -> next unused number (never reuses an id of a deleted item)."""
    numbers = [int(i[len(prefix):]) for i in existing if i.startswith(prefix) and i[len(prefix):].isdigit()]
    return f"{prefix}{max(numbers, default=0) + 1}"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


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

    # ------------------------------------------------------------------ bookings
    def remaining_sessions(self, course_id: str) -> int:
        course = self.problem.courses[course_id]
        return course.sessions_per_week - sum(1 for k in self.schedule.placements if k[0] == course_id)

    def _next_free_session(self, course_id: str):
        for n in range(self.problem.courses[course_id].sessions_per_week):
            if (course_id, n) not in self.schedule.placements:
                return (course_id, n)
        return None

    def _check_block(self, hall_id: str, day: int, period: int):
        """Shared guard: is this hall/day/period a real block of the week? Returns an error or None."""
        p = self.problem
        if hall_id not in p.halls:
            return "Unknown hall."
        if not (0 <= day < p.n_days and 0 <= period < p.n_periods):
            return "That time block is outside the week."
        return None

    @staticmethod
    def _refusal(violations) -> str:
        text = "Cannot book: " + "; ".join(v.message for v in violations) + "."
        if any(v.code == "teacher_unavailable" for v in violations):
            text += " Change their availability on the Setup page, or choose another staff member."
        return text

    def book(self, course_id: str, hall_id: str, day: int, period: int):
        """Book the next unscheduled session of a EXISTING course. Same rules as the solver."""
        p = self.problem
        if course_id not in p.courses:
            return False, "Unknown course."
        error = self._check_block(hall_id, day, period)
        if error:
            return False, error
        key = self._next_free_session(course_id)
        if key is None:
            return False, f"Cannot book: every session of {p.courses[course_id].name} is already scheduled."
        slot = Slot(day, period)
        violations = find_violations(p, self.schedule, key, hall_id, slot)
        if violations:
            return False, self._refusal(violations)
        self.schedule.place(key, Placement(hall_id, slot, pinned=True))
        return True, (f"Booked {p.courses[course_id].name} in {p.halls[hall_id].name} "
                      f"on {p.slot_label(slot)}.")

    def book_new(self, title: str, teacher_id: str, new_staff: str, attendees: int,
                 hall_id: str, day: int, period: int):
        """ONE-OFF booking: any staff member, any event name, any head-count, straight from the
        seat map. We create a one-session 'course' for it so it flows through the very same rules
        (clash, capacity, availability). If the rules refuse it, we roll everything back."""
        p = self.problem
        title = title.strip()
        if not title:
            return False, "Give the booking a name, for example 'Staff meeting' or 'Chemistry revision'."
        if attendees <= 0:
            return False, "Enter how many people will attend."
        error = self._check_block(hall_id, day, period)
        if error:
            return False, error

        created_teacher = None
        if teacher_id == NEW:
            if not new_staff.strip():
                return False, "Enter the new staff member's name."
            created_teacher = _next_id("T", p.teachers)
            # A staff member created on the spot is available all week (edit on Setup to restrict).
            p.teachers[created_teacher] = Teacher(created_teacher, new_staff.strip(), frozenset(p.all_slots()))
            teacher_id = created_teacher
        elif teacher_id not in p.teachers:
            return False, "Choose a staff member."

        course_id = _next_id("C", p.courses)
        p.courses[course_id] = Course(course_id, title, teacher_id, attendees, 1, one_off=True)
        slot, key = Slot(day, period), (course_id, 0)
        violations = find_violations(p, self.schedule, key, hall_id, slot)
        if violations:                                    # ROLLBACK: leave no half-made records behind
            del p.courses[course_id]
            if created_teacher:
                del p.teachers[created_teacher]
            return False, self._refusal(violations)
        self.schedule.place(key, Placement(hall_id, slot, pinned=True))
        return True, (f"Booked {title} for {p.teachers[teacher_id].name} in {p.halls[hall_id].name} "
                      f"on {p.slot_label(slot)}.")

    def move(self, course_id: str, session_no: int, hall_id: str, day: int, period: int):
        """UPDATE a booking: put it in another hall and/or time. Refused (and left untouched) if
        the new place breaks any rule. A session never clashes with itself, so 'same hall,
        different time' works."""
        key = (course_id, session_no)
        p = self.problem
        if key not in self.schedule.placements:
            return False, "That booking no longer exists."
        error = self._check_block(hall_id, day, period)
        if error:
            return False, error
        old, slot = self.schedule.placements[key], Slot(day, period)
        if old.hall_id == hall_id and old.slot == slot:
            return False, "That booking is already there. Pick a different hall or time."
        violations = find_violations(p, self.schedule, key, hall_id, slot)
        if violations:
            return False, "Cannot move: " + "; ".join(v.message for v in violations) + ". The booking was left where it was."
        self.schedule.place(key, Placement(hall_id, slot, pinned=True))   # pinned: the human chose it
        return True, f"Moved {p.courses[course_id].name} to {p.halls[hall_id].name} on {p.slot_label(slot)}."

    def cancel(self, course_id: str, session_no: int):
        key = (course_id, session_no)
        if key not in self.schedule.placements:
            return False, "That booking no longer exists."
        self.schedule.remove(key)
        course = self.problem.courses[course_id]
        if course.one_off:                                # a one-off has no life without its booking
            del self.problem.courses[course_id]
            return True, f"Cancelled {course.name}. The block is free again - click it to book something else."
        return True, (f"Cancelled {course.name} (session {session_no + 1}). It is back in the course list, "
                      f"so you can book it into any free block.")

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

    # ------------------------------------------------------------------ reports
    def _unplaced(self) -> list:
        """Every session still off the timetable, each with its explanation. Empty until the
        solver has run once (before that, 'unscheduled' is just the starting state)."""
        if not self.solved:
            return []
        placed = self.schedule.placements
        return [explain(self.problem, self.schedule, k) for k in sorted(self.problem.sessions())
                if k not in placed]

    def conflicts(self) -> list:
        """TRUE conflicts: sessions with no valid hall/time left at all."""
        return [c for c in self._unplaced() if c.options == 0]

    def waiting(self) -> list:
        """Sessions that are simply not placed YET (a new course, a cancelled booking): valid
        choices exist. Kept apart from conflicts so adding a course doesn't look like an error."""
        return [c for c in self._unplaced() if c.options > 0]

    def apply_repair(self, suggestion: Suggestion):
        try:
            apply_suggestion(self.problem, self.schedule, suggestion)
        except ValueError as err:
            return False, str(err)
        return True, "Repair applied and verified against every rule."

    # ------------------------------------------------------------------ setup: create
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
        return True, f"Added course {name.strip()}. Click a green block to book it, or run Auto-schedule."

    # ------------------------------------------------------------------ setup: update
    def _revalidate(self) -> int:
        """After an input is edited, bookings may no longer fit (smaller hall, shorter teacher
        hours, fewer sessions). Rebuild the schedule keeping only bookings that still obey every
        rule, and release the rest. Returns how many were released."""
        p = self.problem
        fresh, released = Schedule(p), 0
        for key in sorted(self.schedule.placements):
            placement = self.schedule.placements[key]
            course = p.courses.get(key[0])
            fits = (course is not None and key[1] < course.sessions_per_week
                    and placement.hall_id in p.halls
                    and not find_violations(p, fresh, key, placement.hall_id, placement.slot))
            if fits:
                fresh.place(key, placement)
            else:
                released += 1
                if course is not None and course.one_off:
                    del p.courses[key[0]]
        self.schedule = fresh
        return released

    def _released_note(self, released: int) -> str:
        return f" {_plural(released, 'booking')} no longer fit and {'was' if released == 1 else 'were'} released." if released else ""

    def update_hall(self, hall_id: str, name: str, capacity: int):
        if hall_id not in self.problem.halls:
            return False, "Hall not found."
        if not name.strip() or capacity <= 0:
            return False, "A hall needs a name and a capacity above zero."
        self.problem.halls[hall_id] = Hall(hall_id, name.strip(), capacity)
        return True, f"Updated hall {name.strip()}." + self._released_note(self._revalidate())

    def update_teacher(self, teacher_id: str, name: str, days: list, first_period: int, last_period: int):
        if teacher_id not in self.problem.teachers:
            return False, "Teacher not found."
        if not name.strip():
            return False, "A teacher needs a name."
        try:
            slots = availability_slots(days, first_period, last_period,
                                       self.problem.day_names, self.problem.n_periods)
        except ValueError as err:
            return False, str(err)
        self.problem.teachers[teacher_id] = Teacher(teacher_id, name.strip(), slots)
        return True, f"Updated {name.strip()}." + self._released_note(self._revalidate())

    def update_course(self, course_id: str, name: str, teacher_id: str, size: int, sessions: int):
        p = self.problem
        course = p.courses.get(course_id)
        if course is None:
            return False, "Course not found."
        if not name.strip() or teacher_id not in p.teachers:
            return False, "A course needs a name and an existing teacher."
        sessions = 1 if course.one_off else sessions
        if size <= 0 or not (1 <= sessions <= p.n_days):
            return False, f"Size must be positive and sessions must be 1-{p.n_days} (a course meets once a day)."
        p.courses[course_id] = replace(course, name=name.strip(), teacher_id=teacher_id,
                                       size=size, sessions_per_week=sessions)
        return True, f"Updated {name.strip()}." + self._released_note(self._revalidate())

    # ------------------------------------------------------------------ setup: delete
    def delete(self, kind: str, item_id: str):
        p = self.problem
        if kind == "hall" and item_id in p.halls:
            for k in [k for k, pl in self.schedule.placements.items() if pl.hall_id == item_id]:
                self.schedule.remove(k)               # free its bookings first
                if p.courses[k[0]].one_off:           # a one-off has no life without its booking
                    del p.courses[k[0]]
            del p.halls[item_id]
            return True, "Hall deleted (its bookings were removed)."
        if kind == "course" and item_id in p.courses:
            for k in [k for k in self.schedule.placements if k[0] == item_id]:
                self.schedule.remove(k)
            del p.courses[item_id]
            return True, "Course deleted."
        if kind == "teacher" and item_id in p.teachers:
            if any(c.teacher_id == item_id for c in p.courses.values()):
                return False, "Cannot delete a teacher who still has courses or bookings. Delete or reassign those first."
            del p.teachers[item_id]
            return True, "Teacher deleted."
        return False, "Nothing to delete."
"""
constraints.py - the RULES of timetabling, one small function per rule.

PARADIGM: predicate functions (functional style). Every rule has the same shape:
    rule(problem, schedule, session, hall_id, slot) -> Violation | None
"None" means "this placement is fine for me". Because every rule looks the same we can
keep them in a list (RULES) and add a new rule without touching the solver at all.
Analogy: a row of inspectors at an airport gate; each checks one thing, and you only
board if every inspector waves you through.

These are HARD constraints (must never be broken). Nothing here changes any state.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from .models import Problem, SessionKey, Slot
from .schedule import Schedule


@dataclass(frozen=True)
class Violation:
    code: str                              # machine-readable, e.g. "room_busy"
    message: str                           # human-readable, shown in the UI
    blocker: Optional[SessionKey] = None   # the existing booking in the way (if any)


Rule = Callable[[Problem, Schedule, SessionKey, str, Slot], Optional[Violation]]

# Plain-English names used in the conflict report summary.
RULE_TITLES = {
    "teacher_unavailable": "Teacher not available",
    "teacher_busy": "Teacher already teaching",
    "room_busy": "Hall already booked",
    "room_too_small": "Hall too small",
    "course_same_day": "Course already meets that day",
}


def teacher_available(problem, schedule, key, hall_id, slot):
    teacher = problem.teachers[problem.courses[key[0]].teacher_id]
    if slot not in teacher.available:
        return Violation("teacher_unavailable",
                         f"{teacher.name} is not available on {problem.slot_label(slot)}")
    return None


def teacher_free(problem, schedule, key, hall_id, slot):
    teacher = problem.teachers[problem.courses[key[0]].teacher_id]
    occupant = schedule.teacher_occupant(teacher.id, slot)
    # `occupant == key` means "it's me, already here" - moving a session onto its own
    # current slot must not count as a clash with itself.
    if occupant is not None and occupant != key:
        other = problem.courses[occupant[0]].name
        return Violation("teacher_busy",
                         f"{teacher.name} is already teaching {other} on {problem.slot_label(slot)}",
                         blocker=occupant)
    return None


def room_free(problem, schedule, key, hall_id, slot):
    occupant = schedule.room_occupant(hall_id, slot)
    if occupant is not None and occupant != key:
        other = problem.courses[occupant[0]].name
        return Violation("room_busy",
                         f"{problem.halls[hall_id].name} is already booked for {other} "
                         f"on {problem.slot_label(slot)}",
                         blocker=occupant)
    return None


def room_big_enough(problem, schedule, key, hall_id, slot):
    course, hall = problem.courses[key[0]], problem.halls[hall_id]
    # Exactly-full is allowed (size == capacity); only strictly bigger is a violation.
    if course.size > hall.capacity:
        return Violation("room_too_small",
                         f"{hall.name} seats {hall.capacity} but {course.name} has {course.size} students")
    return None


def course_once_per_day(problem, schedule, key, hall_id, slot):
    occupant = schedule.course_on_day(key[0], slot.day)
    if occupant is not None and occupant != key:
        return Violation("course_same_day",
                         f"{problem.courses[key[0]].name} already meets on {problem.day_names[slot.day]}")
    return None


# The registry. Order matters only for speed: cheap, most-often-failing rules first.
RULES: tuple = (teacher_available, teacher_free, room_free, room_big_enough, course_once_per_day)


def find_violations(problem, schedule, key, hall_id, slot) -> list:
    """Run EVERY rule and collect all complaints (used for explanations and the advisor)."""
    results = (rule(problem, schedule, key, hall_id, slot) for rule in RULES)
    return [v for v in results if v is not None]


def is_valid(problem, schedule, key, hall_id, slot) -> bool:
    """Fast yes/no for the solver: stops at the first failing rule (short-circuit)."""
    return all(rule(problem, schedule, key, hall_id, slot) is None for rule in RULES)


def validate_schedule(problem: Problem, schedule: Schedule) -> list:
    """INDEPENDENT VERIFIER. Rebuilds the schedule from scratch, one booking at a time,
    re-checking every rule. It shares no state with the solver, so a solver bug can never
    quietly produce a clashing timetable ("trust, but verify").
    Returns a list of problem descriptions - an empty list means the schedule is clean."""
    problems = []
    fresh = Schedule(problem)
    for key in sorted(schedule.placements):
        placement = schedule.placements[key]
        if key[0] not in problem.courses or key[1] >= problem.courses[key[0]].sessions_per_week:
            problems.append(f"{key} is not a real session")
            continue
        if placement.hall_id not in problem.halls:
            problems.append(f"{key} uses unknown hall {placement.hall_id}")
            continue
        for violation in find_violations(problem, fresh, key, placement.hall_id, placement.slot):
            problems.append(f"{key}: {violation.message}")
        fresh.place(key, placement)
    return problems

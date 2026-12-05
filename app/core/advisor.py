"""
advisor.py - the timetable REPAIR ADVISOR ("smallest viable change").

PARADIGM: Strategy pattern. `RepairAdvisor` is a tiny interface (a Protocol). The app only
knows "give me suggestions". Today the implementation is RuleBasedAdvisor (no API key, no
internet). An API-backed advisor could be dropped in later with zero changes elsewhere.
Analogy: same plug socket, different appliance.

PROPOSE, THEN VERIFY: suggestions are only *proposals*. Nothing changes until the user
clicks Apply, and apply_suggestion() re-checks every rule first. This is the same
"keep proposed output separate from verified data" discipline the brief asks of AI output.

"Smallest change" is measured by how many existing things must change:
    extend_availability: 1 change  (a teacher agrees to one extra slot)
    move_blocker:        2 changes (move one booking, then place this one)
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Optional, Protocol

from .constraints import find_violations, is_valid
from .models import Placement, Problem, SessionKey, Slot
from .schedule import Schedule


@dataclass(frozen=True)
class Suggestion:
    kind: str                       # "extend_availability" | "move_blocker"
    session: SessionKey             # the unplaced session we are fixing
    hall_id: str
    slot: Slot
    changes: int
    summary: str                    # sentence shown to the user
    score: float                    # lower = better
    teacher_id: Optional[str] = None
    blocker: Optional[SessionKey] = None
    blocker_hall_id: Optional[str] = None
    blocker_slot: Optional[Slot] = None

    # --- round-trip through HTML form fields (all values are strings) ---
    def to_fields(self) -> dict:
        f = {"kind": self.kind, "course_id": self.session[0], "session_no": str(self.session[1]),
             "hall_id": self.hall_id, "day": str(self.slot.day), "period": str(self.slot.period)}
        if self.teacher_id:
            f["teacher_id"] = self.teacher_id
        if self.blocker is not None:
            f.update(b_course_id=self.blocker[0], b_session_no=str(self.blocker[1]),
                     b_hall_id=self.blocker_hall_id, b_day=str(self.blocker_slot.day),
                     b_period=str(self.blocker_slot.period))
        return f

    @staticmethod
    def from_fields(f: dict) -> "Suggestion":
        """Rebuild a suggestion from form data. Raises KeyError/ValueError on bad input."""
        blocker = blocker_slot = None
        if "b_course_id" in f:
            blocker = (f["b_course_id"], int(f["b_session_no"]))
            blocker_slot = Slot(int(f["b_day"]), int(f["b_period"]))
        return Suggestion(kind=f["kind"], session=(f["course_id"], int(f["session_no"])),
                          hall_id=f["hall_id"], slot=Slot(int(f["day"]), int(f["period"])),
                          changes=0, summary="", score=0.0, teacher_id=f.get("teacher_id"),
                          blocker=blocker, blocker_hall_id=f.get("b_hall_id"), blocker_slot=blocker_slot)


class RepairAdvisor(Protocol):
    def suggest(self, problem: Problem, schedule: Schedule, key: SessionKey, limit: int = 3) -> list: ...


class RuleBasedAdvisor:
    """Scores candidate fixes with plain rules (no AI call needed)."""

    def suggest(self, problem, schedule, key, limit=3):
        course = problem.courses[key[0]]
        halls = sorted(problem.halls.values(), key=lambda h: (h.capacity, h.id))   # best fit first
        found, seen_extend = [], set()

        for slot in problem.all_slots():
            for hall in halls:
                violations = find_violations(problem, schedule, key, hall.id, slot)
                if len(violations) != 1:        # only look at placements that are ONE problem away
                    continue
                v = violations[0]
                if v.code == "teacher_unavailable" and slot not in seen_extend:
                    seen_extend.add(slot)       # one suggestion per slot (best-fit hall wins)
                    found.append(self._extend(problem, schedule, key, course, hall, slot))
                elif v.code in ("room_busy", "teacher_busy") and v.blocker is not None:
                    move = self._move(problem, schedule, key, course, hall, slot, v.blocker)
                    if move:
                        found.append(move)

        found.sort(key=lambda s: (s.score, s.slot, s.hall_id))
        return found[:limit]

    # ---- candidate builders ----
    @staticmethod
    def _score(problem, schedule, course, slot, changes):
        # Fewer changes dominates; then prefer days where the teacher is lightly loaded;
        # the tiny slot-index term just makes ties deterministic (earlier slot wins).
        load = schedule.teacher_sessions_on_day(course.teacher_id, slot.day)
        return changes * 10 + load + (slot.day * problem.n_periods + slot.period) / 1000

    def _extend(self, problem, schedule, key, course, hall, slot):
        teacher = problem.teachers[course.teacher_id]
        return Suggestion(
            kind="extend_availability", session=key, hall_id=hall.id, slot=slot, changes=1,
            teacher_id=teacher.id,
            summary=f"Ask {teacher.name} to also teach on {problem.slot_label(slot)}, "
                    f"then place {course.name} in {hall.name}.",
            score=self._score(problem, schedule, course, slot, 1))

    def _move(self, problem, schedule, key, course, hall, slot, blocker):
        placement = schedule.placements.get(blocker)
        if placement is None or placement.pinned:       # never disturb hand-made bookings
            return None
        sim = schedule.copy()                           # experiment on a COPY, never the real sheet
        sim.remove(blocker)
        if find_violations(problem, sim, key, hall.id, slot):
            return None
        sim.place(key, Placement(hall.id, slot))
        alt = next(((h.id, s) for s in problem.all_slots()
                    for h in sorted(problem.halls.values(), key=lambda h: (h.capacity, h.id))
                    if is_valid(problem, sim, blocker, h.id, s)), None)
        if alt is None:
            return None                                 # the blocker has nowhere else to go
        b_course = problem.courses[blocker[0]]
        return Suggestion(
            kind="move_blocker", session=key, hall_id=hall.id, slot=slot, changes=2,
            blocker=blocker, blocker_hall_id=alt[0], blocker_slot=alt[1],
            summary=f"Move {b_course.name} (session {blocker[1] + 1}) to {problem.halls[alt[0]].name} on "
                    f"{problem.slot_label(alt[1])}, then place {course.name} in {hall.name} on "
                    f"{problem.slot_label(slot)}.",
            score=self._score(problem, schedule, course, slot, 2))


def apply_suggestion(problem: Problem, schedule: Schedule, s: Suggestion) -> None:
    """VERIFY, then apply. Raises ValueError (and changes nothing) if any rule would break.
    Applied bookings are pinned so a later auto-solve will not undo the human's decision."""
    if s.session[0] not in problem.courses or s.hall_id not in problem.halls:
        raise ValueError("That suggestion refers to something that no longer exists.")
    if s.session in schedule.placements:
        raise ValueError("That session has already been scheduled.")

    if s.kind == "extend_availability":
        teacher = problem.teachers.get(problem.courses[s.session[0]].teacher_id)
        if teacher is None:
            raise ValueError("Teacher not found.")
        original = teacher
        problem.teachers[teacher.id] = replace(teacher, available=teacher.available | {s.slot})
        violations = find_violations(problem, schedule, s.session, s.hall_id, s.slot)
        if violations:
            problem.teachers[teacher.id] = original      # roll back the availability change
            raise ValueError("Cannot apply: " + "; ".join(v.message for v in violations))
        schedule.place(s.session, Placement(s.hall_id, s.slot, pinned=True))

    elif s.kind == "move_blocker":
        if s.blocker is None or s.blocker not in schedule.placements:
            raise ValueError("The booking that needed to move no longer exists.")
        if schedule.placements[s.blocker].pinned:
            raise ValueError("That booking was made by hand and will not be moved automatically.")
        sim = schedule.copy()                            # all-or-nothing: work on a copy first
        sim.remove(s.blocker)
        for key, hall_id, slot in ((s.session, s.hall_id, s.slot),
                                   (s.blocker, s.blocker_hall_id, s.blocker_slot)):
            violations = find_violations(problem, sim, key, hall_id, slot)
            if violations:
                raise ValueError("Cannot apply: " + "; ".join(v.message for v in violations))
            sim.place(key, Placement(hall_id, slot, pinned=True))
        schedule.load_from(sim)                          # only now touch the real schedule
    else:
        raise ValueError(f"Unknown suggestion type: {s.kind}")

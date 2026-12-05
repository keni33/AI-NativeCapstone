"""
solver.py - the timetable solver.

PARADIGM: Constraint Satisfaction Problem (CSP) solved by BACKTRACKING search.
  variables = sessions that need a place
  domain    = every (hall, slot) a session could go in
  constraints = the rules in constraints.py

Analogy: seating guests at a wedding. Seat someone; if that makes some other guest
impossible to seat, undo the last choice and try the next one.

Three ideas make plain backtracking fast enough to be useful:
 1. MRV (most-constrained-variable first): always place the session with the FEWEST
    remaining options. Hard cases fail early instead of after hours of wasted work.
 2. FORWARD CHECKING: after every placement, re-count options for all waiting sessions.
    If any has ZERO options we stop that branch immediately (a "dead end").
 3. VALUE ORDERING (best fit): try the smallest hall that fits first, so big halls stay
    free for big classes.

Because real inputs can be impossible, solve() never just fails: it drops the session that
keeps hitting dead ends, records WHY in the conflict report, and solves the rest.
Everything is deterministic (sorted order, strict '<' tie-breaks): same input -> same output.
"""
from __future__ import annotations

import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .constraints import RULE_TITLES, find_violations, is_valid
from .models import Placement, Problem, SessionKey
from .schedule import Schedule


@dataclass
class Conflict:
    """One session that is not on the timetable, and the reasons why."""
    session: SessionKey
    reasons: list = field(default_factory=list)   # e.g. ["Teacher not available in 150 of 200 ..."]
    options: int = 0                               # valid (hall, slot) choices that exist right now


@dataclass
class SolveResult:
    schedule: Schedule
    conflicts: list
    steps: int            # search nodes visited (a measure of work done)
    elapsed: float        # seconds
    exhausted: bool       # True if the safety budget ran out and we fell back to greedy


def static_candidates(problem: Problem, key: SessionKey) -> list:
    """All (hall, slot) pairs that can NEVER be ruled out by other bookings:
    the teacher works then and the hall is big enough. Computed once per session, so the
    search only re-checks the *dynamic* rules (clashes) at every step."""
    course = problem.courses[key[0]]
    teacher = problem.teachers[course.teacher_id]
    halls = sorted((h for h in problem.halls.values() if h.capacity >= course.size),
                   key=lambda h: (h.capacity, h.id))          # best-fit first
    slots = sorted(s for s in teacher.available
                   if 0 <= s.day < problem.n_days and 0 <= s.period < problem.n_periods)
    return [(h.id, s) for s in slots for h in halls]


def _prune_impossible(problem, schedule, todo, cands):
    """CHEAP NECESSARY-CONDITION CHECK before the expensive search.
    A course meets at most once a day, so it needs as many usable DAYS as unplaced sessions.
    If a teacher only works 2 days but the course needs 3 sessions, one session is impossible
    no matter what - detecting that now avoids a huge pointless search."""
    by_course = defaultdict(list)
    for key in todo:
        by_course[key[0]].append(key)
    dropped = set()
    for course_id, keys in by_course.items():
        usable_days = {slot.day for _, slot in cands[keys[0]]}
        used_days = {p.slot.day for k, p in schedule.placements.items() if k[0] == course_id}
        free_days = len(usable_days - used_days)
        surplus = len(keys) - free_days
        if surplus > 0:
            dropped.update(sorted(keys)[-surplus:])           # drop the highest-numbered ones
    return [k for k in todo if k not in dropped], sorted(dropped)


def _greedy(problem, schedule, todo, cands):
    """Safety net: no backtracking, just 'take the first valid option'. Always finishes."""
    failed = []
    for key in sorted(todo, key=lambda k: (len(cands[k]), k)):
        choice = next(((h, s) for h, s in cands[key] if is_valid(problem, schedule, key, h, s)), None)
        if choice:
            schedule.place(key, Placement(choice[0], choice[1]))
        else:
            failed.append(key)
    return failed


def solve(problem: Problem, base: Schedule = None,
          max_steps: int = 3000, time_limit_s: float = 2.5) -> SolveResult:
    """Build a clash-free timetable.
    `base`: an existing schedule. Its PINNED (hand-made) bookings are kept untouched;
    everything else is solved afresh around them."""
    started = time.monotonic()
    deadline = started + time_limit_s
    schedule = Schedule(problem)

    # 1. Keep human bookings (only if they are still valid for the current inputs).
    if base is not None:
        for key, placement in sorted(base.placements.items()):
            if placement.pinned and is_valid(problem, schedule, key, placement.hall_id, placement.slot):
                schedule.place(key, placement)

    todo = sorted(k for k in problem.sessions() if k not in schedule.placements)
    cands = {k: static_candidates(problem, k) for k in todo}

    # 2. Cheap impossibility check.
    todo, unplaceable = _prune_impossible(problem, schedule, todo, cands)

    # 3. Backtracking search, with state shared via closure variables.
    steps = 0
    exhausted = False
    dead_ends: Counter = Counter()

    def search(remaining: list) -> bool:
        nonlocal steps, exhausted
        if not remaining:
            return True                                   # every session placed
        steps += 1
        if steps > max_steps or time.monotonic() > deadline:
            exhausted = True                              # budget hit: stop everything
            return False

        # MRV + forward checking in one pass over the waiting sessions.
        best_key, best_options = None, []
        for key in remaining:
            options = [(h, s) for h, s in cands[key] if is_valid(problem, schedule, key, h, s)]
            if not options:
                dead_ends[key] += 1                       # remember who starves
                return False                              # prune this whole branch
            if best_key is None or len(options) < len(best_options):   # strict '<' = stable ties
                best_key, best_options = key, options

        rest = [k for k in remaining if k != best_key]
        for hall_id, slot in best_options:
            schedule.place(best_key, Placement(hall_id, slot))     # try it...
            if search(rest):
                return True
            schedule.remove(best_key)                              # ...undo it (backtrack)
            if exhausted:
                return False
        return False

    while todo:
        if search(todo):
            todo = []
            break
        if exhausted:
            break
        # The whole tree failed: the session that starved most often is the culprit.
        victim = dead_ends.most_common(1)[0][0] if dead_ends else todo[0]
        unplaceable.append(victim)
        todo = [k for k in todo if k != victim]

    # 4. Budget ran out? Finish with the always-terminating greedy pass.
    if todo:
        unplaceable.extend(_greedy(problem, schedule, todo, cands))

    conflicts = [explain(problem, schedule, k) for k in sorted(set(unplaceable))]
    return SolveResult(schedule, conflicts, steps, time.monotonic() - started, exhausted)


def explain(problem: Problem, schedule: Schedule, key: SessionKey) -> Conflict:
    """WHY can't this session be placed? Try every hall/slot and count which rules fail.
    The counts become sentences like 'Hall too small in 40 of 200 combinations'."""
    counts: Counter = Counter()
    total = options = 0
    for slot in problem.all_slots():
        for hall in problem.halls.values():
            total += 1
            violations = find_violations(problem, schedule, key, hall.id, slot)
            if not violations:
                options += 1
            for v in violations:
                counts[v.code] += 1
    reasons = [f"{RULE_TITLES[code]}: {n} of {total} hall/time combinations"
               for code, n in counts.most_common()]
    if options:
        reasons.insert(0, f"{options} valid hall/time choices exist - run the solver or book one by hand")
    return Conflict(key, reasons, options)

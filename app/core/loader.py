"""
loader.py - reads the CSV inputs with Pandas and builds a validated Problem.

WHY validate here: a bad CSV (unknown teacher, blank cell, period 99) should produce one
clear error at the door, not a mysterious crash inside the solver. Analogy: the security
guard checks tickets at the entrance, so nobody inside has to.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .models import DEFAULT_DAYS, DEFAULT_PERIODS, Course, Hall, Problem, Slot, Teacher

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def availability_slots(days, first_period: int, last_period: int, day_names, n_periods) -> frozenset:
    """Expand 'these days, periods first..last (1-based)' into a set of Slot objects."""
    if not days:
        raise ValueError("A teacher needs at least one available day.")
    if not (1 <= first_period <= last_period <= n_periods):
        raise ValueError(f"Periods must satisfy 1 <= first <= last <= {n_periods}.")
    for d in days:
        if not (0 <= d < len(day_names)):
            raise ValueError(f"Unknown day number {d}.")
    return frozenset(Slot(d, p - 1) for d in days for p in range(first_period, last_period + 1))


def problem_from_frames(teachers: pd.DataFrame, halls: pd.DataFrame, courses: pd.DataFrame,
                        day_names=None, period_labels=None) -> Problem:
    day_names = list(day_names or DEFAULT_DAYS)
    period_labels = list(period_labels or DEFAULT_PERIODS)
    day_index = {name.lower(): i for i, name in enumerate(day_names)}

    hall_map = {r.id: Hall(r.id, r.name, int(r.capacity)) for r in halls.itertuples()}

    teacher_map = {}
    for r in teachers.itertuples():
        try:
            days = [day_index[d.strip().lower()] for d in r.days.split("|") if d.strip()]
        except KeyError as bad:
            raise ValueError(f"Teacher {r.id}: unknown day {bad}") from None
        slots = availability_slots(days, int(r.first_period), int(r.last_period),
                                   day_names, len(period_labels))
        teacher_map[r.id] = Teacher(r.id, r.name, slots)

    course_map = {}
    for r in courses.itertuples():
        if r.teacher_id not in teacher_map:
            raise ValueError(f"Course {r.id} refers to unknown teacher {r.teacher_id}")
        size, sessions = int(r.size), int(r.sessions_per_week)
        if size <= 0 or sessions <= 0:
            raise ValueError(f"Course {r.id}: size and sessions must be positive")
        if sessions > len(day_names):
            raise ValueError(f"Course {r.id}: at most {len(day_names)} sessions (once per day)")
        course_map[r.id] = Course(r.id, r.name, r.teacher_id, size, sessions)

    return Problem(teacher_map, hall_map, course_map, day_names, period_labels)


def load_problem(data_dir: Path = DATA_DIR) -> Problem:
    # dtype=str + keep_default_na=False: read everything as text so blanks never turn into NaN.
    read = lambda name: pd.read_csv(Path(data_dir) / name, dtype=str, keep_default_na=False)
    return problem_from_frames(read("teachers.csv"), read("halls.csv"), read("courses.csv"))

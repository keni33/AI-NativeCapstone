"""exporter.py - Pandas DataFrames for the CSV downloads (timetable + conflict report)."""
from __future__ import annotations

import pandas as pd

TIMETABLE_COLUMNS = ["day", "period", "time", "course_id", "course", "session", "teacher",
                     "hall", "students", "capacity", "booked_by"]


def timetable_frame(problem, schedule) -> pd.DataFrame:
    rows = []
    for (course_id, session_no), p in schedule.placements.items():
        course, hall = problem.courses[course_id], problem.halls[p.hall_id]
        rows.append({
            "day": p.slot.day, "period": p.slot.period + 1,
            "time": f"{problem.day_names[p.slot.day]} {problem.period_labels[p.slot.period]}",
            "course_id": course_id, "course": course.name, "session": session_no + 1,
            "teacher": problem.teachers[course.teacher_id].name, "hall": hall.name,
            "students": course.size, "capacity": hall.capacity,
            "booked_by": "manual" if p.pinned else "solver"})
    frame = pd.DataFrame(rows, columns=TIMETABLE_COLUMNS)
    return frame.sort_values(["day", "period", "hall"]).reset_index(drop=True)


def conflicts_frame(problem, conflicts) -> pd.DataFrame:
    rows = [{"course_id": c.session[0], "course": problem.courses[c.session[0]].name,
             "session": c.session[1] + 1, "valid_options": c.options,
             "reasons": " | ".join(c.reasons)} for c in conflicts]
    return pd.DataFrame(rows, columns=["course_id", "course", "session", "valid_options", "reasons"])


def to_csv(frame: pd.DataFrame) -> str:
    return frame.to_csv(index=False)

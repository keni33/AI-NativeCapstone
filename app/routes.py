"""
routes.py - the thin "waiter": receive a request, call the core "kitchen", render a page.

No scheduling logic lives here. Handlers follow the Post/Redirect/Get pattern: a POST
changes something, then redirects (303) to a GET page with a flash message in the URL, so
refreshing the browser never re-submits a form.
"""
from __future__ import annotations

from pathlib import Path
from typing import List
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from .core.advisor import RepairAdvisor, RuleBasedAdvisor, Suggestion
from .core.exporter import conflicts_frame, timetable_frame, to_csv
from .core.grid import FULL_THRESHOLD, build_grid, week_stats
from .store import Store

TEMPLATE_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATE_DIR))
router = APIRouter()


# ---- dependencies (FastAPI injects these; tests can override them) ----
def get_store(request: Request) -> Store:
    return request.app.state.store


def get_advisor() -> RepairAdvisor:
    return RuleBasedAdvisor()


# ---- helpers ----
def render(request: Request, name: str, store: Store, **ctx):
    """Render a page with the values every page needs (flash message, conflict badge)."""
    q = request.query_params
    base = {"msg": q.get("msg"), "level": q.get("level", "ok"),
            "conflict_count": len(store.conflicts())}
    return templates.TemplateResponse(request, name, {**base, **ctx})


def back(path: str, message: str, ok: bool, **params) -> RedirectResponse:
    query = urlencode({**params, "msg": message, "level": "ok" if ok else "error"})
    return RedirectResponse(f"{path}?{query}", status_code=303)


def csv_response(text: str, filename: str) -> Response:
    return Response(text, media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})


# ---- timetable (the seat map) ----
@router.get("/", response_class=HTMLResponse)
def timetable(request: Request, day: int = 0, store: Store = Depends(get_store)):
    p = store.problem
    day = max(0, min(day, p.n_days - 1))
    bookable = [(c, store.remaining_sessions(c.id)) for c in p.courses.values()
                if store.remaining_sessions(c.id) > 0]
    return render(request, "timetable.html", store, active="timetable", day=day,
                  day_names=p.day_names, period_labels=p.period_labels, n_periods=p.n_periods,
                  rows=build_grid(p, store.schedule, day), stats=week_stats(p, store.schedule),
                  bookable=bookable, solved=store.solved, result=store.last_result,
                  full_pct=round(FULL_THRESHOLD * 100))


@router.post("/book")
def book(course_id: str = Form(...), hall_id: str = Form(...), day: int = Form(...),
         period: int = Form(...), store: Store = Depends(get_store)):
    ok, msg = store.book(course_id, hall_id, day, period)
    return back("/", msg, ok, day=day)


@router.post("/cancel")
def cancel(course_id: str = Form(...), session_no: int = Form(...), day: int = Form(0),
           store: Store = Depends(get_store)):
    ok, msg = store.cancel(course_id, session_no)
    return back("/", msg, ok, day=day)


@router.post("/solve")
def solve_route(day: int = Form(0), store: Store = Depends(get_store)):
    ok, msg = store.solve()
    return back("/", msg, ok, day=day)


# ---- conflict report + repair advisor ----
@router.get("/conflicts", response_class=HTMLResponse)
def conflicts(request: Request, store: Store = Depends(get_store),
              advisor: RepairAdvisor = Depends(get_advisor)):
    p = store.problem
    items = []
    for c in store.conflicts():
        course = p.courses[c.session[0]]
        # Only suggest repairs when the session is genuinely blocked (no valid option exists).
        suggestions = [] if c.options else advisor.suggest(p, store.schedule, c.session)
        items.append({"conflict": c, "course": course, "teacher": p.teachers[course.teacher_id],
                      "suggestions": [(s, s.to_fields()) for s in suggestions]})
    return render(request, "conflicts.html", store, active="conflicts", items=items, solved=store.solved)


@router.post("/repair/apply")
async def repair_apply(request: Request, store: Store = Depends(get_store)):
    fields = {k: str(v) for k, v in (await request.form()).items()}
    try:
        suggestion = Suggestion.from_fields(fields)
    except (KeyError, ValueError):
        return back("/conflicts", "That suggestion was not valid.", False)
    ok, msg = store.apply_repair(suggestion)
    return back("/conflicts", msg, ok)


# ---- setup (teacher / hall / course inputs) ----
@router.get("/setup", response_class=HTMLResponse)
def setup(request: Request, store: Store = Depends(get_store)):
    p = store.problem
    teacher_rows = []
    for t in p.teachers.values():
        days = sorted({s.day for s in t.available})
        periods = sorted({s.period for s in t.available})
        teacher_rows.append({"t": t, "days": ", ".join(p.day_names[d] for d in days),
                             "periods": f"P{periods[0] + 1}-P{periods[-1] + 1}" if periods else "-"})
    return render(request, "setup.html", store, active="setup", p=p, teacher_rows=teacher_rows)


@router.post("/setup/halls")
def add_hall(name: str = Form(...), capacity: int = Form(...), store: Store = Depends(get_store)):
    ok, msg = store.add_hall(name, capacity)
    return back("/setup", msg, ok)


@router.post("/setup/teachers")
def add_teacher(name: str = Form(...), days: List[int] = Form([]), first_period: int = Form(...),
                last_period: int = Form(...), store: Store = Depends(get_store)):
    ok, msg = store.add_teacher(name, days, first_period, last_period)
    return back("/setup", msg, ok)


@router.post("/setup/courses")
def add_course(name: str = Form(...), teacher_id: str = Form(...), size: int = Form(...),
               sessions: int = Form(...), store: Store = Depends(get_store)):
    ok, msg = store.add_course(name, teacher_id, size, sessions)
    return back("/setup", msg, ok)


@router.post("/setup/delete/{kind}/{item_id}")
def delete_item(kind: str, item_id: str, store: Store = Depends(get_store)):
    ok, msg = store.delete(kind, item_id)
    return back("/setup", msg, ok)


@router.post("/setup/reset")
def reset(store: Store = Depends(get_store)):
    store.reset()
    return back("/setup", "Sample data restored and the timetable cleared.", True)


# ---- exports + JSON API ----
@router.get("/export/timetable.csv")
def export_timetable(store: Store = Depends(get_store)):
    return csv_response(to_csv(timetable_frame(store.problem, store.schedule)), "timetable.csv")


@router.get("/export/conflicts.csv")
def export_conflicts(store: Store = Depends(get_store)):
    return csv_response(to_csv(conflicts_frame(store.problem, store.conflicts())), "conflicts.csv")


@router.get("/api/timetable")
def api_timetable(day: int = 0, store: Store = Depends(get_store)):
    """Machine-readable seat map for one day (handy for demos and other front-ends)."""
    p = store.problem
    day = max(0, min(day, p.n_days - 1))
    cells = [{"hall": c.hall.name, "period": c.slot.period + 1, "time": p.period_labels[c.slot.period],
              "state": c.state.value, "course": c.course_name, "students": c.attendees,
              "capacity": c.capacity}
             for row in build_grid(p, store.schedule, day) for c in row.cells]
    return {"day": p.day_names[day], "full_threshold": FULL_THRESHOLD,
            "stats": week_stats(p, store.schedule), "cells": cells}

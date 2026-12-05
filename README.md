# Hall Scheduler - Automated Timetable Constraint Solver (Project 1)

A booking system for school halls. It places classes into halls and time slots with a
backtracking constraint solver, shows the result as a brick-style seat map (like an airline
seat picker), explains anything it cannot place, and suggests the smallest fix.

Stack: Python, FastAPI, Jinja2 templates, Pandas, pytest. No JavaScript libraries.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload                          # open http://127.0.0.1:8000
python -m pytest                                       # run the tests
```

If the web tests fail with `get_logger() takes 1 positional argument`, an incompatible
`opentelemetry-api` is installed. Fix: `pip install "opentelemetry-api<1.46"`.

## The seat map (colour rule)

| Colour | Meaning |
|---|---|
| Green | Free: nothing booked in that hall at that time. Click to book. |
| Yellow | Booked: a class is scheduled and the hall has room to spare. |
| Red, blinking | Full: a class is booked and fills 90% or more of the hall's seats. |

The 90% line is one constant (`FULL_THRESHOLD` in `app/core/grid.py`). Every block also
shows a text tag (Free / Booked / Full), so colour is never the only signal. Blinking stops
for users who set "reduce motion" in their operating system.

## What each project requirement became

| Brief says | Where it lives |
|---|---|
| Teacher and room inputs | Sample CSVs in `app/data/`, plus add/delete forms on the Setup page |
| Constraint rules | `app/core/constraints.py` - five predicate functions in a registry |
| Timetable solver | `app/core/solver.py` - backtracking with MRV, forward checking, best-fit ordering |
| Conflict report | Conflicts page + CSV: each unplaced session with counted reasons |
| AI repair advisor (rule-based) | `app/core/advisor.py` - smallest-change suggestions, verified on apply |
| Tested core flows | `tests/` - 33 tests: rules, solver, advisor, colour rule, web flows |
| Sample data, demo, README | `app/data/`, the demo script below, this file |

## Design decisions (the "why")

1. **Core logic has no web code.** `app/core/` never imports FastAPI. Routes are thin
   (request in, core call, page out). That is why the core is testable in milliseconds.
2. **Rules are small predicate functions in a list.** Adding a rule means writing one
   function and adding it to `RULES`; the solver does not change.
3. **Backtracking, not optimisation.** Timetabling has hard "never" rules, which fit
   constraint satisfaction. Three tricks keep it fast: pick the most constrained session
   first (MRV), prune as soon as any waiting session has zero options (forward checking),
   and try the smallest hall that fits first so big halls stay free for big classes.
4. **Impossible input never crashes the solver.** A cheap pre-check catches sessions that
   cannot fit (a course needs one distinct day per session). If the search still fails, the
   session that starves most is dropped and explained. A step and time budget guarantees the
   solver always finishes, falling back to a greedy pass.
5. **Trust, but verify.** `validate_schedule()` rebuilds the timetable from scratch and
   re-checks every rule, sharing no state with the solver. The tests use it on every result.
6. **Determinism.** Sorted inputs and strict tie-breaks mean the same data gives the same
   timetable, so tests and demos never flake.
7. **Manual bookings are pinned.** A hand-made booking uses the same rules as the solver and
   is never moved by Auto-schedule.
8. **Propose, then verify.** Repair suggestions change nothing until you click Apply, and
   Apply re-checks every rule (stale suggestions are refused). Applied fixes are pinned.
9. **In-memory state.** Simplest thing that works for a prototype; only `app/store.py`
   would change to add SQLite. A server restart returns to the sample data.

## The repair advisor and the API-integrated option

The advisor is rule-based (no API key). "Smallest change" means fewest edits:
extend a teacher's availability by one slot (1 change), or move one existing booking and
place the new one (2 changes). `RepairAdvisor` is a Protocol, so an AI-API advisor can be
added as another class. The rule to keep: save the AI's proposals separately, and only
export what `apply_suggestion()` verifies, which is exactly how proposals work today.

## Known limits

- Hard rules only; there are no soft preferences such as "avoid late periods".
- Very large inputs may hit the search budget (the greedy fallback keeps results valid).
- No login and no CSRF protection: this is a single-user prototype.
- Teacher availability is a day set plus a period range, not arbitrary slots.

## 2-minute demo script

1. Open the Timetable page: coloured blocks, one conflict badge. Point out green / yellow / red.
2. Click a green block, book a course. Try a clashing booking to see the refusal message.
3. Click a yellow block, cancel it. Press Auto-schedule and watch it refill.
4. Open Conflicts: read the reasons for Further Maths, then Apply the first fix.
5. Show the timetable CSV and run `python -m pytest`.

## Layout

```
hall-scheduler/
  app/
    main.py            app factory + static files
    routes.py          thin URL handlers (Post/Redirect/Get)
    store.py           in-memory state, validation of inputs
    core/              pure Python, no web imports
      models.py        dataclasses
      schedule.py      booking sheet with O(1) clash indexes
      constraints.py   rules + independent validator
      solver.py        backtracking CSP solver + conflict explanations
      advisor.py       rule-based repair advisor
      grid.py          colour rule + seat-map view model
      loader.py        Pandas CSV loading + validation
      exporter.py      Pandas CSV exports
    data/              sample teachers, halls, courses
    templates/         Jinja2 pages
    static/style.css   brick-block styling
  tests/
  requirements.txt  pytest.ini  README.md
```

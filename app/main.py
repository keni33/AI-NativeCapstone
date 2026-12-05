"""
main.py - builds the FastAPI app (an "app factory", so tests can build their own copy).

Run it:   uvicorn app.main:app --reload     then open http://127.0.0.1:8000
"""
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from .routes import router
from .store import Store

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(store: Store = None, auto_solve: bool = False) -> FastAPI:
    app = FastAPI(title="Hall Scheduler")
    app.state.store = store or Store.from_sample()       # one Store per app instance
    if auto_solve:
        app.state.store.solve()                          # demo convenience: open with a filled map
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    app.include_router(router)
    return app


# The instance uvicorn serves. It auto-solves so the first page load already shows the
# green / yellow / red blocks (and one real conflict to demo the repair advisor).
app = create_app(auto_solve=True)

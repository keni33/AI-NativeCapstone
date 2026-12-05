"""A few smoke tests through the real web layer (FastAPI TestClient + Jinja2 templates)."""
import pytest
from fastapi.testclient import TestClient

from app.core.loader import DATA_DIR, load_problem
from app.main import create_app
from app.store import Store


@pytest.fixture
def client():
    # A fresh Store per test: dependency injection means no state leaks between tests.
    return TestClient(create_app(Store(lambda: load_problem(DATA_DIR))), follow_redirects=True)


def test_home_renders_the_seat_map(client):
    page = client.get("/")
    assert page.status_code == 200
    assert 'class="seatmap"' in page.text and "block free" in page.text


def test_solve_shows_all_three_colours_and_a_conflict_badge(client):
    page = client.post("/solve", data={"day": 0})
    assert "block scheduled" in page.text and "block full" in page.text
    assert 'class="badge"' in page.text


def test_manual_booking_then_clash_is_refused(client):
    ok = client.post("/book", data={"course_id": "C1", "hall_id": "H1", "day": 0, "period": 0})
    assert "Booked Mathematics" in ok.text
    clash = client.post("/book", data={"course_id": "C8", "hall_id": "H1", "day": 0, "period": 0})
    assert "Cannot book" in clash.text and "already booked" in clash.text


def test_booking_a_hall_that_is_too_small_is_refused(client):
    page = client.post("/book", data={"course_id": "C1", "hall_id": "H5", "day": 0, "period": 0})
    assert "Cannot book" in page.text and "seats 30" in page.text


def test_cancel_frees_the_block(client):
    client.post("/book", data={"course_id": "C1", "hall_id": "H1", "day": 0, "period": 0})
    page = client.post("/cancel", data={"course_id": "C1", "session_no": 0, "day": 0})
    assert "Cancelled Mathematics" in page.text


def test_conflict_page_lists_reasons_and_repairs_end_to_end(client):
    client.post("/solve", data={"day": 0})
    page = client.get("/conflicts")
    assert "Further Maths" in page.text and "Teacher not available" in page.text
    assert "Apply this fix" in page.text
    # Apply the first suggestion by replaying its hidden fields, like the browser would.
    import re
    form = re.search(r'<form method="post" action="/repair/apply".*?</form>', page.text, re.S).group(0)
    fields = dict(re.findall(r'name="([^"]+)" value="([^"]*)"', form))
    done = client.post("/repair/apply", data=fields)
    assert "Repair applied" in done.text
    assert "Every session is on the timetable" in done.text


def test_csv_exports_and_json_api(client):
    client.post("/solve", data={"day": 0})
    csv = client.get("/export/timetable.csv")
    assert csv.headers["content-type"].startswith("text/csv")
    assert csv.text.splitlines()[0].startswith("day,period,time,course_id")
    assert client.get("/export/conflicts.csv").text.startswith("course_id,course")
    api = client.get("/api/timetable?day=0").json()
    assert api["day"] == "Mon" and {c["state"] for c in api["cells"]} <= {"free", "scheduled", "full"}


def test_setup_add_and_guarded_delete(client):
    assert "Added hall Annex" in client.post("/setup/halls", data={"name": "Annex", "capacity": 60}).text
    refused = client.post("/setup/delete/teacher/T1")                 # T1 still has courses
    assert "Cannot delete a teacher" in refused.text
    bad = client.post("/setup/courses", data={"name": "X", "teacher_id": "T1", "size": 10, "sessions": 9})
    assert "once a day" in bad.text


def test_reset_restores_sample_data(client):
    client.post("/solve", data={"day": 0})
    page = client.post("/setup/reset")
    assert "Sample data restored" in page.text
    assert "0 of 23 sessions placed" in client.get("/").text.replace("<b>", "").replace("</b>", "")

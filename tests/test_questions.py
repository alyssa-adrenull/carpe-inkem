"""The small question a day on the Journal page, and its paper version."""
from datetime import date, timedelta

import pytest

from carpeinkem.questions import QUESTIONS, question_for
from carpeinkem.server import create_app
from carpeinkem.store import Store


@pytest.fixture
def app(tmp_path):
    app = create_app(tmp_path, "pw")
    app.store = app.accounts.store(app.accounts.all()[0])
    app.store.save_settings(timezone="UTC")
    return app


@pytest.fixture
def client(app):
    c = app.test_client()
    assert c.post("/login", data={"password": "pw"}).status_code == 302
    return c


DAY = date(2026, 3, 9)  # a Monday


def test_questions_fit_any_day():
    assert len(set(QUESTIONS)) == len(QUESTIONS) and all(q.endswith("?") and len(q) <= 70 and "today" not in q.lower() for q in QUESTIONS)
    assert question_for(DAY) == question_for(DAY) != question_for(DAY + timedelta(1))


def test_an_answer_keeps_its_question(app, client):
    page, ask = f"/journal?day={DAY}", QUESTIONS[3]
    assert "Not sure what to write?" in client.get(page).text and question_for(DAY).replace("'", "&#39;") in client.get(page).text
    client.post(f"/journal/{DAY}", data={"line": "Soup", "seen": "", "ask": ask})
    assert f"<small>{ask}</small>Soup" in client.get(page).text
    # A clash keeps the question that was picked, and an answer can turn into an ordinary line.
    assert f'name="ask" value="{QUESTIONS[0]}"' in client.post(f"/journal/{DAY}", data={"line": "Bread", "seen": "", "ask": QUESTIONS[0]}).text
    assert app.store.journal.ask(DAY) == ask
    client.post(f"/journal/{DAY}/star", data={"on": "1"})
    assert f"<small>{ask}</small>Soup" in client.get("/year/2026").text
    client.post(f"/journal/{DAY}", data={"line": "Soup", "seen": "Soup", "ask": ""})
    assert app.store.journal.ask(DAY) == "" and "Not sure what to write?" not in client.get(page).text
    client.post(f"/journal/{DAY}", data={"line": "Soup", "seen": "Soup", "ask": "Made up?"})
    assert app.store.journal.ask(DAY) == ""


def test_hiding_them(client):
    client.post("/journal/questions", data={"on": "0"})
    text = client.get("/journal").text
    assert "Not sure what to write?" not in text and "Show a small question each day" in text
    client.post("/journal/questions", data={"on": "1"})
    assert "Not sure what to write?" in client.get("/journal").text


def test_on_paper(app, client):
    app.store.save_settings(week_starts="monday")
    app.store.journal.save(DAY, "Zanzibar", "", QUESTIONS[3])
    app.store.journal.save(DAY + timedelta(1), "Not an answer", "")
    empty, saved = (client.get(f"/paper/questions?day={DAY}&fill={i}").text for i in ("", "1"))
    assert all(question_for(DAY + timedelta(i)).replace("'", "&#39;") in empty for i in range(7)) and "Zanzibar" not in empty
    assert "Zanzibar" in saved and QUESTIONS[3] in saved and "Not an answer" not in saved
    assert QUESTIONS[3] in client.get(f"/paper/journal?day={DAY}&fill=1").text and f"<h3>{QUESTIONS[3]}</h3>" in client.get(f"/paper/day?day={DAY}&fill=1").text


def test_journals_from_before(app):
    store = app.store
    with store.db() as db:
        db.executescript("DROP TABLE journal; CREATE TABLE journal (day TEXT PRIMARY KEY, line TEXT NOT NULL, star INTEGER NOT NULL DEFAULT 0); INSERT INTO journal VALUES ('2026-03-09', 'Old', 1);")
        db.execute("PRAGMA user_version = 0")  # not checked since the update, see store.RUN
    assert Store(store.folder, store.key).journal.year(2026) == [{"day": DAY, "line": "Old", "star": True, "ask": ""}]

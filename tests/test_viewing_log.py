"""I2: how many times you switched to a ticker or came back to it, and when.

All tests use a fake clock, so nothing here waits for real time.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from rulemark.app import create_app
from rulemark.config import Settings
from rulemark.demo import DemoProvider
from rulemark.kept_notes import KeptNotes
from rulemark.viewing_log import KEEP_DAYS, Clock, ViewingLog

ISRAEL = ZoneInfo("Asia/Jerusalem")
SECOND = 1000
MINUTE = 60 * SECOND
HOUR = 60 * MINUTE
DAY = 24 * HOUR


def israel_time(*parts) -> int:
    return int(datetime(*parts, tzinfo=ISRAEL).timestamp() * 1000)


class FakeClock(Clock):
    """Time moves only when a test moves it."""

    def __init__(self, start=None):
        super().__init__(ISRAEL)
        self.time = start or israel_time(2026, 12, 15, 14, 22, 35)

    def now_ms(self):
        return self.time

    def steady_ms(self):
        return self.time

    def forward(self, ms):
        self.time += ms


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def log(clock):
    """The public edition (in memory), recording."""
    viewing_log = ViewingLog(KeptNotes(), clock=clock)
    viewing_log.set_recording("roy", True)
    clock.forward(HOUR)
    return viewing_log


@pytest.fixture
def open_personal(tmp_path, clock):
    """Opens the edition that keeps its log in a file; again after a restart."""
    def open_log():
        return ViewingLog(KeptNotes(tmp_path / "r.sqlite"), tmp_path / "viewing-log.sqlite", clock=clock)
    return open_log


def times(log, window="20m", user="roy"):
    """symbol -> its times in one window."""
    return {card["symbol"]: card["times"][window] for card in log.summary(user)["cards"]}


def window(log, name):
    return next(w for w in log.summary("roy")["windows"] if w["id"] == name)


# ---------- one second ----------

@pytest.mark.parametrize("gap,expected", [(0, 1), (1000, 1), (1001, 2)])
def test_actions_within_one_second_of_the_first_count_once(log, clock, gap, expected):
    log.check("roy", "ARVO", "select")
    clock.forward(gap)
    log.check("roy", "ARVO", "select")
    assert len(times(log)["ARVO"]) == expected


def test_a_merged_check_has_the_time_of_the_first_and_the_ticker_of_the_last(log, clock):
    first = clock.time
    log.check("roy", "ARVO", "select")
    clock.forward(600)
    log.check("roy", "CRYN", "select")
    assert times(log) == {"CRYN": [first]}


def test_coming_back_by_clicking_another_ticker_is_one_check_for_that_ticker(log, clock):
    log.check("roy", "ARVO", "return")
    clock.forward(25)  # measured in the focus test
    log.check("roy", "BLTX", "select")
    assert list(times(log)) == ["BLTX"]


def test_a_return_never_changes_the_ticker_that_was_selected(log, clock):
    log.check("roy", "BLTX", "select")
    clock.forward(300)
    log.check("roy", "ARVO", "return")
    assert list(times(log)) == ["BLTX"]


def test_the_second_does_not_slide(log, clock):
    for _ in range(3):  # at 0, 0.7 and 1.4 s: the third is more than a second after the first
        log.check("roy", "ARVO", "select")
        clock.forward(700)
    assert len(times(log)["ARVO"]) == 2


def test_each_user_has_their_own_second(log):
    log.set_recording("dana", True)
    log.check("roy", "ARVO", "select")
    log.check("dana", "BLTX", "select")
    assert list(times(log)) == ["ARVO"] and list(times(log, user="dana")) == ["BLTX"]


# ---------- only after a yes ----------

def test_nothing_is_stored_without_an_answer_or_after_a_no(clock):
    log = ViewingLog(KeptNotes(), clock=clock)
    log.check("roy", "ARVO", "select")
    log.set_recording("roy", False)
    log.check("roy", "ARVO", "select")
    clock.forward(MINUTE)
    log.set_recording("roy", True)
    assert times(log) == {}


def test_a_check_just_before_stop_is_not_changed_by_one_just_after(log, clock):
    log.check("roy", "ARVO", "select")
    log.set_recording("roy", False)
    log.check("roy", "BLTX", "select")
    log.set_recording("roy", True)
    clock.forward(100)
    log.check("roy", "CRYN", "select")  # within a second of the first, but after a stop
    assert sorted(times(log)) == ["ARVO", "CRYN"]


# ---------- windows ----------

def test_the_20_minute_window_starts_on_a_whole_minute(clock):
    log = ViewingLog(KeptNotes(), clock=clock)
    log.set_recording("roy", True)
    assert window(log, "20m")["from"] == israel_time(2026, 12, 15, 14, 2)
    assert window(log, "20m")["to"] == clock.time


def test_a_check_leaves_the_20_minutes_but_stays_in_today(log, clock):
    log.check("roy", "ARVO", "select")
    clock.forward(22 * MINUTE)
    assert times(log, "20m") == {"ARVO": []}
    assert len(times(log, "today")["ARVO"]) == 1


def test_today_starts_at_midnight(open_personal, clock):
    clock.time = israel_time(2026, 12, 14, 23, 59, 59)
    log = open_personal()
    log.set_recording("roy", True)
    log.check("roy", "ARVO", "select")
    clock.forward(2 * SECOND)
    log.check("roy", "ARVO", "select")
    assert times(log, "today")["ARVO"] == [israel_time(2026, 12, 15, 0, 0, 1)]
    assert len(times(log, "7d")["ARVO"]) == 2


def test_just_after_midnight_the_20_minutes_reach_into_yesterday(clock):
    """In the public edition "today" is then the shorter window."""
    clock.time = israel_time(2026, 12, 14, 23, 55)
    log = ViewingLog(KeptNotes(), clock=clock)
    log.set_recording("roy", True)
    log.check("roy", "ARVO", "select")
    clock.forward(10 * MINUTE)
    assert len(times(log, "20m")["ARVO"]) == 1 and times(log, "today")["ARVO"] == []


def test_seven_days_are_today_and_the_six_calendar_days_before(open_personal, clock):
    clock.time = israel_time(2026, 12, 8, 23, 59)
    log = open_personal()
    log.set_recording("roy", True)
    log.check("roy", "ARVO", "select")  # one minute too old
    clock.time = israel_time(2026, 12, 9, 0, 0)
    log.check("roy", "BLTX", "select")
    clock.time = israel_time(2026, 12, 15, 14, 22)
    assert window(log, "7d")["from"] == israel_time(2026, 12, 9)
    assert list(times(log, "7d")) == ["BLTX"]


@pytest.mark.parametrize("today,six_days_before", [
    ((2026, 10, 26), (2026, 10, 20)),  # summer time ended on 25 October: one day had 25 hours
    ((2026, 3, 28), (2026, 3, 22)),    # summer time began on 27 March: one day had 23 hours
])
def test_days_start_at_midnight_also_across_a_clock_change(open_personal, clock, today, six_days_before):
    clock.time = israel_time(*today, 12)
    log = open_personal()
    assert window(log, "today")["from"] == israel_time(*today)
    assert window(log, "7d")["from"] == israel_time(*six_days_before)


def test_the_public_edition_has_no_seven_days_and_no_30_days(log, open_personal):
    public, personal = log.summary("roy"), open_personal().summary("roy")
    assert [w["id"] for w in public["windows"]] == ["20m", "today"]
    assert public["keep_days"] is None
    assert [w["id"] for w in personal["windows"]] == ["20m", "today", "7d"]
    assert personal["keep_days"] == KEEP_DAYS == 30


# ---------- pauses ----------

def test_a_window_with_no_recording_at_all_is_off_and_not_zero(log, clock):
    log.check("roy", "ARVO", "select")
    log.set_recording("roy", False)
    assert window(log, "20m")["recorded"]  # part of it was recorded
    clock.forward(22 * MINUTE)
    assert not window(log, "20m")["recorded"]
    assert window(log, "today")["recorded"]


def test_a_pause_is_listed_with_its_start_and_end(log, clock):
    stopped = clock.time
    log.set_recording("roy", False)
    assert log.summary("roy")["pauses"] == [{"from": stopped, "to": None}]
    clock.forward(HOUR)
    log.set_recording("roy", True)
    assert log.summary("roy")["pauses"] == [{"from": stopped, "to": stopped + HOUR}]


def test_a_pause_across_the_edge_of_the_longest_window_is_listed_and_an_older_one_is_not(open_personal, clock):
    clock.time = israel_time(2026, 12, 7, 12)
    log = open_personal()
    log.set_recording("roy", True)
    for hours_off in (1, 48):  # the second one ends on 9 December, inside the seven days
        clock.forward(HOUR)
        log.set_recording("roy", False)
        clock.forward(hours_off * HOUR)
        log.set_recording("roy", True)
    clock.time = israel_time(2026, 12, 15, 14)
    (pause,) = log.summary("roy")["pauses"]
    assert pause["to"] - pause["from"] == 48 * HOUR


def test_stopping_twice_makes_one_pause(log, clock):
    log.set_recording("roy", False)
    clock.forward(MINUTE)
    log.set_recording("roy", False)
    assert len(log.summary("roy")["pauses"]) == 1


# ---------- which tickers are listed ----------

def test_tickers_with_a_check_or_a_rule_are_listed_alphabetically(log, clock):
    log.notes.save_own_rule("roy", "DLMR", "max once an hour")
    for symbol in ("EMBR", "ARVO", "ARVO"):
        log.check("roy", symbol, "select")
        clock.forward(2 * SECOND)
    cards = log.summary("roy")["cards"]
    assert [c["symbol"] for c in cards] == ["ARVO", "DLMR", "EMBR"]
    assert [len(c["times"]["20m"]) for c in cards] == [2, 0, 1]
    assert cards[0]["rule"] is None and cards[1]["rule"]["text"] == "max once an hour"


# ---------- restart ----------

def test_the_personal_log_and_its_pauses_survive_a_restart(open_personal, clock):
    log = open_personal()
    log.set_recording("roy", True)
    log.check("roy", "ARVO", "select")
    clock.forward(MINUTE)
    log.set_recording("roy", False)
    before = log.summary("roy")
    log.close()
    assert open_personal().summary("roy") == before


def test_the_public_log_is_gone_after_a_restart_but_the_answer_and_rules_stay(tmp_path, clock):
    log = ViewingLog(KeptNotes(tmp_path / "r.sqlite"), clock=clock)
    log.set_recording("roy", True)
    log.check("roy", "ARVO", "select")
    log.notes.save_own_rule("roy", "BLTX", "my rule")
    log.close()
    clock.forward(HOUR)
    summary = ViewingLog(KeptNotes(tmp_path / "r.sqlite"), clock=clock).summary("roy")
    assert summary["answer"] is True and summary["started"] == clock.time
    assert [c["symbol"] for c in summary["cards"]] == ["BLTX"]
    assert [f.name for f in tmp_path.iterdir()] == ["r.sqlite"]


@pytest.mark.parametrize("answer", [True, False])
def test_a_crash_between_the_answer_and_the_pause_is_repaired_at_start(tmp_path, open_personal, clock, answer):
    log = open_personal()
    log.set_recording("roy", True)
    log.set_recording("roy", not answer)
    log.close()
    clock.forward(MINUTE)
    KeptNotes(tmp_path / "r.sqlite").save_answer("roy", "personal", answer)  # the pause was not saved
    (pause,) = open_personal().summary("roy")["pauses"] or [None]
    assert (pause["to"] is not None) is answer


# ---------- deleting ----------

def test_after_deleting_nothing_from_before_exists_also_not_in_the_file(tmp_path, open_personal, clock):
    log = open_personal()
    log.set_recording("roy", True)
    log.notes.save_own_rule("roy", "BLTX", "my rule")
    log.check("roy", "QQZZ", "select")
    clock.forward(MINUTE)
    log.set_recording("roy", False)
    clock.forward(MINUTE)
    log.set_recording("roy", True)
    log.delete("roy")
    summary = log.summary("roy")
    assert summary["pauses"] == [] and summary["started"] == summary["deleted"] == clock.time
    assert [c["symbol"] for c in summary["cards"]] == ["BLTX"]
    assert summary["answer"] is True
    log.close()
    assert b"QQZZ" not in (tmp_path / "viewing-log.sqlite").read_bytes()


def test_deleting_while_stopped_leaves_recording_stopped(log, clock):
    log.set_recording("roy", False)
    clock.forward(HOUR)
    log.delete("roy")
    summary = log.summary("roy")
    assert summary["answer"] is False
    assert summary["pauses"] == [{"from": clock.time, "to": None}]
    assert not any(w["recorded"] for w in summary["windows"])


def test_a_check_right_after_deleting_is_a_new_one(log, clock):
    log.check("roy", "ARVO", "select")
    log.delete("roy")
    clock.forward(100)
    log.check("roy", "BLTX", "select")
    assert times(log) == {"BLTX": [clock.time]}


def test_deleting_leaves_other_users_alone(log):
    log.set_recording("dana", True)
    log.check("dana", "ARVO", "select")
    log.delete("roy")
    assert list(times(log, user="dana")) == ["ARVO"]


def test_checks_older_than_30_days_are_deleted_at_start_on_write_and_on_read(tmp_path, open_personal, clock):
    def stored():
        import sqlite3
        db = sqlite3.connect(tmp_path / "viewing-log.sqlite")
        try:
            return db.execute("SELECT count(*) FROM checks").fetchone()[0]
        finally:
            db.close()

    log = open_personal()
    log.set_recording("roy", True)
    for use in ("read", "write", "start"):
        log.check("roy", "ARVO", "select")
        clock.forward(30 * DAY - SECOND)
        log.summary("roy")
        assert stored() == 1
        clock.forward(2 * SECOND)
        if use == "read":
            log.summary("roy")
        elif use == "write":
            log.check("roy", "BLTX", "select")
        else:
            log.close()
            log = open_personal()
        assert stored() == (1 if use == "write" else 0)
        log.delete("roy")


# ---------- a damaged file ----------

@pytest.fixture
def damaged(tmp_path, open_personal):
    log = open_personal()
    log.set_recording("roy", True)
    log.notes.save_own_rule("roy", "BLTX", "my rule")
    log.close()
    (tmp_path / "viewing-log.sqlite").write_bytes(b"this is not a database" * 200)
    return open_personal()


def test_a_damaged_log_is_reported_and_does_not_stop_the_rest(damaged):
    assert damaged.summary("roy")["readable"] is False
    damaged.check("roy", "ARVO", "select")  # not stored, and no crash
    assert damaged.notes.own_rules("roy")["BLTX"]["text"] == "my rule"


def test_stop_works_with_a_damaged_log(damaged):
    damaged.set_recording("roy", False)
    assert damaged.notes.answer("roy", "personal") is False


def test_deleting_a_damaged_log_starts_a_new_one(damaged, clock):
    damaged.delete("roy")
    damaged.check("roy", "ARVO", "select")
    summary = damaged.summary("roy")
    assert summary["readable"] is True and summary["started"] == clock.time
    assert [c["symbol"] for c in summary["cards"]] == ["ARVO", "BLTX"]


def test_trying_again_works_once_the_file_is_fine(tmp_path, open_personal, damaged):
    (tmp_path / "viewing-log.sqlite").unlink()
    assert damaged.summary("roy")["readable"] is True


def test_a_file_damaged_while_the_app_runs_can_be_repaired_by_hand(tmp_path, open_personal):
    path = tmp_path / "viewing-log.sqlite"
    log = open_personal()
    log.set_recording("roy", True)
    good = path.read_bytes()
    path.write_bytes(b"x" * len(good))
    assert log.summary("roy")["readable"] is False
    path.unlink()  # possible only because the app let go of the file
    path.write_bytes(good)
    assert log.summary("roy")["readable"] is True


# ---------- over HTTP ----------

@pytest.fixture
def client():
    log = ViewingLog(KeptNotes())
    app = create_app(Settings(_env_file=None), DemoProvider(speed=3000.0), demo=True, viewing_log=log)
    with TestClient(app) as test_client:
        yield test_client


def test_the_whole_flow_over_http(client):
    assert client.get("/api/log").json()["answer"] is None
    assert client.put("/api/log/recording", json={"on": True}).status_code == 204
    assert client.post("/api/log/check", json={"symbol": "arvo", "kind": "select"}).status_code == 204
    (card,) = client.get("/api/log").json()["cards"]
    assert card["symbol"] == "ARVO" and len(card["times"]["20m"]) == 1
    assert client.delete("/api/log").status_code == 204
    assert client.get("/api/log").json()["cards"] == []


def test_unknown_tickers_and_kinds_are_refused(client):
    assert client.post("/api/log/check", json={"symbol": "NOPE", "kind": "select"}).status_code == 404
    assert client.post("/api/log/check", json={"symbol": "ARVO", "kind": "look"}).status_code == 422


def test_the_log_is_never_kept_in_the_browser_cache(client):
    assert client.get("/api/log").headers["cache-control"] == "no-store"


def test_the_reply_has_no_counts_so_number_and_list_cannot_differ(client):
    client.put("/api/log/recording", json={"on": True})
    client.post("/api/log/check", json={"symbol": "ARVO", "kind": "select"})
    (card,) = client.get("/api/log").json()["cards"]
    assert set(card) == {"symbol", "rule", "times"}
    assert all(isinstance(found, list) for found in card["times"].values())

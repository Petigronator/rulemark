"""I1: your own level, your own message, waiting for you when the price gets there."""
import base64
import sqlite3

import pytest
from fastapi.testclient import TestClient

from rulemark.app import User, create_app, get_current_user, this_pc_only
from rulemark.config import Settings
from rulemark.demo import DemoProvider
from rulemark.rules import MAX_AUDIO_BYTES, MAX_RULES, RuleBook, RuleError, sqlite_path

VOICE = b"\x1a\x45\xdf\xa3" + b"fake webm bytes"  # every webm file starts with these four bytes


def book(**kw):
    return RuleBook(**kw)


def add(b, level=95.0, price=100.0, user="roy", symbol="ARVO", **kw):
    return b.add(user, symbol, level, price, **kw)


# ---------- when is a level reached ----------

@pytest.mark.parametrize("level,direction,not_yet,reached", [
    (95.0, "down", [99, 95.01, 120], 95.0), (95.0, "down", [96], 90.0),  # a gap through the level counts
    (105.0, "up", [101, 104.99, 50], 105.0), (105.0, "up", [104], 111.0),
])
def test_a_level_is_reached_from_the_side_the_price_was_on(level, direction, not_yet, reached):
    b = book()
    rule = add(b, level)
    assert rule["direction"] == direction and rule["reached"] is None
    for price in not_yet:
        assert b.on_price("ARVO", price, 1000) == []
    (hit,) = b.on_price("ARVO", reached, 2000)
    assert (hit["id"], hit["reached"], hit["seen"]) == (rule["id"], 2000, False)


def test_a_level_is_reported_once_and_only_for_its_own_symbol():
    b = book()
    add(b)
    assert b.on_price("BLTX", 1.0, 1) == []
    assert len(b.on_price("ARVO", 94, 2)) == 1
    assert b.on_price("ARVO", 93, 3) == []


def test_several_levels_can_be_reached_by_one_price():
    b = book()
    add(b, 95), add(b, 90), add(b, 80)
    assert [r["level"] for r in b.on_price("ARVO", 85, 1)] == [95, 90]


# ---------- what is accepted ----------

@pytest.mark.parametrize("level,code", [(0, "level"), (-1, "level"), (float("nan"), "level"),
                                        (float("inf"), "level"), (100.0, "level_is_price")])
def test_impossible_levels_are_refused(level, code):
    with pytest.raises(RuleError) as err:
        add(book(), level)
    assert err.value.code == code


def test_limits():
    b = book()
    with pytest.raises(RuleError):
        add(b, audio=b"MZ this is a program, not a recording")
    with pytest.raises(RuleError):
        add(b, audio=VOICE + bytes(MAX_AUDIO_BYTES))
    with pytest.raises(RuleError):
        add(b, note="x" * 501)
    for _ in range(MAX_RULES):
        add(b)
    with pytest.raises(RuleError) as err:
        add(b)
    assert err.value.code == "too_many"


# ---------- storage ----------

def test_levels_messages_and_recordings_survive_a_restart(tmp_path):
    path = tmp_path / "new folder" / "r.sqlite"
    b = book(path=path)
    waiting, done = add(b, 95, note="למה קניתי", audio=VOICE), add(b, 99)
    b.on_price("ARVO", 98, 1234)
    b.close()
    again = book(path=path)
    rows = {r["id"]: r for r in again.rules_of("roy")}
    assert rows[waiting["id"]]["note"] == "למה קניתי" and rows[waiting["id"]]["has_audio"]
    assert again.audio("roy", waiting["id"]) == VOICE
    assert rows[done["id"]]["reached"] == 1234
    assert [r["id"] for r in again.on_price("ARVO", 94, 5)] == [waiting["id"]]  # only the waiting one
    again.close()


def test_deleted_recordings_are_gone_from_the_file(tmp_path):
    path = tmp_path / "r.sqlite"
    b = book(path=path)
    secret = b"VERY-PRIVATE-RECORDING" * 2000
    one = add(b, audio=VOICE + secret, note="private words")
    assert b.delete("roy", one["id"]) and b.rules_of("roy") == []
    b.close()
    content = path.read_bytes()
    assert b"VERY-PRIVATE" not in content and b"private words" not in content


def test_one_user_never_sees_or_touches_another_users_rules():
    b = book()
    mine, other = add(b, user="roy", audio=VOICE), add(b, user="dana", audio=VOICE)
    assert [r["id"] for r in b.rules_of("roy")] == [mine["id"]]
    assert b.audio("roy", other["id"]) is None
    assert not b.delete("roy", other["id"]) and not b.mark_seen("roy", other["id"])
    b.delete_all("roy")
    assert [r["id"] for r in b.rules_of("dana")] == [other["id"]]
    assert "user_id" not in mine


def test_a_deleted_level_is_never_reached():
    b = book()
    b.delete("roy", add(b)["id"])
    add(b)
    b.delete_all("roy")
    assert b.on_price("ARVO", 1, 1) == []


def test_sqlite_path():
    assert str(sqlite_path("sqlite:///data/x.sqlite")).replace("\\", "/") == "data/x.sqlite"
    with pytest.raises(ValueError):
        sqlite_path("postgresql://somewhere/db")


# ---------- API ----------

def make_app(**kw):
    return create_app(Settings(_env_file=None), DemoProvider(seed=7, speed=3000.0, warmup_minutes=20),
                      demo=True, **kw)


@pytest.fixture
def client():
    with TestClient(make_app()) as c:
        yield c


def body(client, factor=0.5, **kw):
    price = next(r for r in client.get("/api/symbols").json()["symbols"] if r["symbol"] == "ARVO")["price"]
    return {"symbol": "arvo", "level": round(price * factor, 2), "note": "my reason", **kw}


def test_save_list_listen_delete(client):
    r = client.post("/api/rules", json=body(client, audio=base64.b64encode(VOICE).decode()))
    assert r.status_code == 201
    rule = r.json()
    assert rule["symbol"] == "ARVO" and rule["direction"] == "down" and rule["has_audio"]
    assert client.get("/api/rules").json() == {"rules": [rule]}
    audio = client.get(f"/api/rules/{rule['id']}/audio")
    assert audio.content == VOICE and audio.headers["content-type"] == "audio/webm"
    assert "no-store" in audio.headers["cache-control"]
    assert client.delete(f"/api/rules/{rule['id']}").status_code == 204
    assert client.get("/api/rules").json() == {"rules": []}
    for gone in (client.get(f"/api/rules/{rule['id']}/audio"), client.delete(f"/api/rules/{rule['id']}"),
                 client.put(f"/api/rules/{rule['id']}/seen")):
        assert gone.status_code == 404


def test_a_bad_request_gets_a_code_the_screen_can_translate(client):
    assert client.post("/api/rules", json=body(client, level=-3)).json()["detail"] == "level"
    assert client.post("/api/rules", json=body(client, audio=base64.b64encode(b"nope").decode())).json()["detail"] == "audio"
    assert client.post("/api/rules", json=body(client, symbol="NOPE")).status_code == 404
    assert client.get("/api/rules").json() == {"rules": []}


def test_another_website_cannot_create_a_rule(client):
    """A plain web form can send text/plain without asking first; JSON cannot."""
    import json
    r = client.post("/api/rules", content=json.dumps(body(client)), headers={"content-type": "text/plain"})
    assert r.status_code == 422 and client.get("/api/rules").json() == {"rules": []}


def test_a_website_pointed_at_this_pc_gets_nothing():
    app = make_app()
    this_pc_only(app)
    with TestClient(app, base_url="http://127.0.0.1:8000") as c:
        assert c.get("/api/rules").status_code == 200
        assert c.get("/api/rules", headers={"host": "evil.example"}).status_code == 400


def test_the_screen_is_told_when_the_level_is_reached(client):
    with client.websocket_connect("/ws") as ws:
        rule = client.post("/api/rules", json=body(client, 0.9999)).json()
        for _ in range(4000):
            msg = ws.receive_json()
            if msg["type"] == "rule_reached":
                break
        assert msg["rule"]["id"] == rule["id"] and msg["rule"]["reached"] > 0
    assert client.get("/api/rules").json()["rules"][0]["seen"] is False  # kept for a closed screen
    assert client.put(f"/api/rules/{rule['id']}/seen").status_code == 204
    assert client.get("/api/rules").json()["rules"][0]["seen"] is True


def test_rules_belong_to_the_signed_in_user():
    app = make_app()
    who = {"id": "a"}
    app.dependency_overrides[get_current_user] = lambda: User(who["id"], "x")
    with TestClient(app) as c:
        c.post("/api/rules", json=body(c))
        who["id"] = "b"
        assert c.get("/api/rules").json() == {"rules": []}


def test_nothing_is_written_to_disk_unless_a_file_is_given(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    with TestClient(make_app()) as c:
        c.post("/api/rules", json=body(c))
    assert list(tmp_path.iterdir()) == []


def test_a_broken_file_is_an_error_not_silent_loss(tmp_path):
    path = tmp_path / "r.sqlite"
    path.write_bytes(b"this is not a database, " * 100)
    with pytest.raises(sqlite3.DatabaseError):
        book(path=path)

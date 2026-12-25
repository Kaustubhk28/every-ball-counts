"""python -m pytest. The first tests use a made-up match; the rest check every real one."""
import json
import re
from collections import Counter
from pathlib import Path

import numpy as np
import pytest

from load import ZIP, balls_in, download, load, name_players, read_match
from model import chase_table, chasing, every_chance, read_states, test_model as score_model, train, undecided

ROOT = Path(__file__).parent.parent


# ---------- Reading a match ----------

def ball(total=0, bat=0, wicket=None, **extras):
    made = {"batter": "A", "bowler": "B", "runs": {"batter": bat, "extras": total - bat, "total": total}}
    if extras:
        made["extras"] = extras
    if wicket:
        made["wickets"] = [{"kind": wicket, "player_out": "A"}]
    return made


def a_match(deliveries, **changes):
    outcome = changes.pop("outcome", {"winner": "Reds", "by": {"runs": 1}})
    innings = [{"team": team, "overs": [{"over": 0, "deliveries": deliveries}]} for team in ("Reds", "Blues")]
    innings[1]["target"] = {"overs": 20, "runs": 30, **changes.pop("target", {})}
    return {"innings": innings + changes.pop("more", []), "info": {
        "outcome": outcome, "dates": ["2024-04-01"], "event": {}, "venue": "Some Ground, Pune",
        "registry": {"people": {"A": "a1", "B": "b1"}}}}


def test_extras_and_wickets():
    _, balls = read_match(1, a_match([
        ball(1, wides=1), ball(5, bat=4, noballs=1), ball(1, legbyes=1),
        ball(wicket="retired hurt"), ball(wicket="run out"), ball(4, bat=4)]))
    first = balls[:6]
    assert [b["extra"] for b in first] == ["w", "n", "l", "", "", ""]
    assert [b["is_legal"] for b in first] == [0, 0, 1, 1, 1, 1]
    assert [b["is_wicket"] for b in first] == [0, 0, 0, 0, 1, 0]
    assert sum(b["total"] for b in first) == 11


def test_matches_that_need_care():
    assert read_match(1, a_match([ball()], outcome={"result": "no result"})) is None
    rain, _ = read_match(1, a_match([ball()], target={"overs": 9.2}))
    assert rain["rain"] and rain["target_balls"] == 56 and rain["city"] == "Pune"
    super_over = {"team": "Blues", "super_over": True, "overs": [{"over": 0, "deliveries": [ball(6, bat=6)]}]}
    tie, balls = read_match(1, a_match([ball()], outcome={"result": "tie", "eliminator": "Blues"}, more=[super_over]))
    assert tie["winner"] == "Blues" and tie["super_over"] and len(balls) == 2


def test_overs_and_names():
    assert [balls_in(overs) for overs in (20, 9.2, "0.5")] == [120, 56, 5]
    names = name_players({"p1": Counter({"S Kumar": 9}), "p2": Counter({"S Kumar": 2}), "p3": Counter({"R Das": 1, "R Dass": 5})})
    assert names == {"p1": "S Kumar", "p2": "S Kumar (2)", "p3": "R Dass"}


# ---------- Every real match ----------

@pytest.fixture(scope="session")
def db():
    return load(ZIP if ZIP.exists() else download())


@pytest.fixture(scope="session")
def states(db):
    return read_states(db)


def test_scores_agree_with_the_official_ones(db):
    wrong = db.execute("""
        select count(*) from matches m
        join states a on a.match_id = m.match_id and a.innings = 1 and a.is_last
        join states b on b.match_id = m.match_id and b.innings = 2 and b.is_last
        where not m.rain and (
            a.score + 1 <> m.target
            or m.winner <> case when m.super_over then m.winner when b.score >= m.target then m.chased else m.batted_first end
            or (m.super_over and a.score <> b.score))""").fetchone()[0]
    assert wrong == 0
    odd = db.execute("select count(*) from states where wickets_left not between 0 and 10 or balls_left not between 0 and 120")
    assert odd.fetchone()[0] == 0


def test_matchups_count_every_ball_once(db):
    faced = db.execute("select sum(balls), sum(runs), sum(outs) from matchups").fetchone()
    bowled = db.execute("""select count(*) filter (extra <> 'w'), sum(bat_runs) from balls""").fetchone()
    assert faced[:2] == bowled
    assert 0 < faced[2] < db.execute("select sum(is_wicket) from balls").fetchone()[0]


# ---------- The model ----------

def test_the_table_counts_back_from_the_last_ball():
    # A league where every ball is a dot, a single or a six, equally often.
    runs = np.tile([0, 1, 6], 400)
    league = {"season": np.full(1200, 1.0), "total": runs, "is_legal": np.ones(1200), "is_wicket": np.zeros(1200),
              "balls_left": np.repeat(np.arange(120), 10), "wickets_left": np.full(1200, 10.0)}
    table = chase_table(league, [1])
    assert table[1, 10, 1] == pytest.approx(1 / 3 + 1 / 3 + 0.5 / 3)  # a dot ties it, a single or six wins it
    assert table[1, 10, 2] == pytest.approx(1 / 3 + 0.5 / 3)
    assert table[1, 10, 7] == pytest.approx(0.5 / 3)
    assert table[2, 10, 12] == pytest.approx(1 / 9)
    assert table[3, 10, 19] == pytest.approx(0.5 / 27)  # three sixes tie it
    assert table[3, 10, 20] == 0


def test_harder_chases_are_never_likelier(states):
    *_, model, table = train(states, np.unique(states["season"]))
    rows = undecided(states, 2)
    needed, wickets, balls, usual = (states[name][rows] for name in ("runs_needed", "wickets_left", "balls_left", "usual_score"))

    def chance(needed, wickets):
        return 1 - model.predict_proba(chasing(needed, wickets, balls, usual, table))[:, 1]

    now = chance(needed, wickets)
    assert (chance(needed + 1, wickets) <= now + 1e-3).all()
    assert (chance(needed, np.maximum(wickets - 1, 1)) <= now + 1e-3).all()
    last_ball = (balls == 1) & (needed == 4)
    assert 0.25 < now[last_ball].mean() < 0.5  # Teams got home in about a third of these.


def test_a_replay_never_knows_its_own_season(states):
    few = np.isin(states["season"], [2022, 2023, 2024])
    small = {name: values[few] for name, values in states.items()}
    swapped = dict(small, first_team_won=np.where(small["season"] == 2023, 1 - small["first_team_won"], small["first_team_won"]))
    playing = (small["season"] == 2023) & (undecided(small, 1) | undecided(small, 2))
    assert np.array_equal(every_chance(small)[playing], every_chance(swapped)[playing])


def test_the_model_beats_guessing(states):
    report = score_model(states)
    assert report["matches"] >= 400
    assert report["error"] < 0.8 * report["error_guessing"]
    assert all(abs(band["said"] - band["happened"]) < 0.12 for band in report["bands"])


# ---------- The website ----------

@pytest.fixture(scope="session")
def data():
    if not (ROOT / "data" / "index.json").exists():
        pytest.skip("Run python build.py first")
    return {file.stem: json.loads(file.read_text(encoding="utf-8")) for file in (ROOT / "data").glob("*.json")}


def test_every_replay_adds_up_to_its_score(data):
    index, count = data["index"], 0
    for match in index["matches"]:
        for innings, score in zip(data[str(match["season"])][str(match["id"])], match["scores"]):
            balls = innings["balls"]
            count += len(balls)
            runs = sum(b[2] + (int(b[3][1:]) if b[3] else 0) for b in balls)
            outs = sum(len(b) > 5 and b[6] != "retired hurt" for b in balls)
            assert f"{runs}/{outs}" == score
            assert all(0 <= b[4] <= 1000 and b[0] < len(index["players"]) for b in balls)
    assert count == index["balls"]
    assert len(index["players"]) == len(set(index["players"]))


def test_the_page_has_everything_it_asks_for():
    page, script = ((ROOT / name).read_text(encoding="utf-8") for name in ("index.html", "app.js"))
    ids = re.findall(r'id="([^"]+)"', page)
    assert len(ids) == len(set(ids))
    assert set(re.findall(r"\$\('([^']+)'\)", script)) <= set(ids)
    for file in re.findall(r'(?:href|src)="([^":#]+)"', page) + ["preview.png"]:
        assert (ROOT / file).exists(), file

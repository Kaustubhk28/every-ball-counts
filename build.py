"""Builds the website's data: python build.py, or python build.py --fresh for Cricsheet's latest matches."""
import json
import sys
from collections import defaultdict

import numpy as np

from load import HERE, ZIP, download, load
from model import every_chance, read_states, test_model

DATA = HERE / "data"
COMEBACKS = 12


def rows_of(db, query):
    found = db.execute(query)
    names = [column[0] for column in found.description]
    return [dict(zip(names, row)) for row in found.fetchall()]


def write(name, value):
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    (DATA / f"{name}.json").write_text(text, encoding="utf-8", newline="\n")


def lowest_points(states, chance):
    """The ball after which each match's eventual winner looked least likely to win."""
    lowest = {}
    fair = (states["rain"] == 0) & ~np.isnan(states["first_team_won"])
    # The end of the first innings is a jump between two models, not something that happened on the field.
    fair &= ~((states["innings"] == 1) & (states["is_last"] == 1))
    winner = np.where(states["first_team_won"] == 1, chance, 1 - chance)
    for row in np.flatnonzero(fair):
        match = int(states["match_id"][row])
        if match not in lowest or winner[row] < winner[lowest[match]]:
            lowest[match] = row
    return {match: (row, float(winner[row])) for match, row in lowest.items()}


def describe(match, states, row):
    """What the winner was up against at its lowest point."""
    balls, wickets = int(states["balls_left"][row]), int(states["wickets_left"][row])
    plural = "" if wickets == 1 else "s"
    if states["innings"][row] == 1:
        batting, lost = match["batted_first"], 10 - wickets
        overs = f"{(120 - balls) // 6}.{(120 - balls) % 6}"
        return f"{batting} were {int(states['score'][row])}/{lost} after {overs} overs"
    needed = int(states["runs_needed"][row])
    return f"{match['chased']} needed {needed} from {balls} balls with {wickets} wicket{plural} left"


def build(db):
    DATA.mkdir(exist_ok=True)
    states = read_states(db)
    chance = every_chance(states)

    # In the order they first played, so a new player never changes anyone else's number.
    players = rows_of(db, "select player, name from players order by rowid")
    index = {p["player"]: i for i, p in enumerate(players)}
    matches = {m["match_id"]: m for m in rows_of(db, "select * exclude (match_order) from matches order by match_order")}

    # One file per season, so opening a match only loads that year.
    replays = defaultdict(dict)
    balls = rows_of(db, "select * from balls order by match_id, innings, seq")
    assert len(balls) == len(chance)
    for ball, value in zip(balls, chance):
        season = replays[matches[ball["match_id"]]["season"]]
        innings = season.setdefault(ball["match_id"], [{"overs": [], "balls": []} for _ in range(2)])[ball["innings"] - 1]
        if ball["over"] == len(innings["overs"]):
            innings["overs"].append(len(innings["balls"]))
        entry = [index[ball["batter"]], index[ball["bowler"]], ball["bat_runs"],
                 f"{ball['extra']}{ball['extra_runs']}" if ball["extra"] else 0, round(value * 1000)]
        if ball["out_player"]:
            entry += [index[ball["out_player"]], ball["out_how"]]
        innings["balls"].append(entry)
    for season, found in replays.items():
        write(season, found)

    lowest = lowest_points(states, chance)
    comebacks = sorted(lowest, key=lambda match: lowest[match][1])[:COMEBACKS]
    totals = {(t["match_id"], t["innings"]): f"{int(t['score'])}/{10 - int(t['wickets_left'])}"
              for t in rows_of(db, "select match_id, innings, score, wickets_left from states where is_last")}

    write("index", {
        "players": [p["name"] for p in players],
        "matches": [{
            "id": match, "date": m["date"], "season": m["season"], "stage": m["stage"], "city": m["city"],
            "first": m["batted_first"], "second": m["chased"], "winner": m["winner"], "result": m["result"],
            "scores": [totals[match, 1], totals[match, 2]], "target": m["target"], "balls": m["target_balls"],
            "rain": m["rain"],
        } for match, m in matches.items()],
        "comebacks": [{
            "id": match, "chance": round(lowest[match][1], 3),
            "innings": int(states["innings"][lowest[match][0]]), "ball": int(states["seq"][lowest[match][0]]),
            "story": describe(matches[match], states, lowest[match][0]),
        } for match in comebacks],
        "model": test_model(states),
        "balls": len(balls),
    })
    write("matchups", [[index[m["batter"]], index[m["bowler"]], *list(m.values())[2:]]
                       for m in rows_of(db, "select * from matchups")])


if __name__ == "__main__":
    if "--fresh" in sys.argv or not ZIP.exists():
        download()
    build(load())
    print(f"Wrote {sum(1 for _ in DATA.glob('*.json'))} files, "
          f"{sum(f.stat().st_size for f in DATA.glob('*.json')) / 1e6:.1f} MB")

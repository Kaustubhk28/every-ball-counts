"""Reads Cricsheet's IPL files and works out the state of the match after every ball."""
import json
import re
import tempfile
import urllib.request
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

import duckdb

HERE = Path(__file__).parent
SOURCE = "https://cricsheet.org/downloads/ipl_json.zip"
ZIP = HERE / "raw" / "ipl_json.zip"

# Cricsheet's extras, as the letters a scorer would write. 'p' is a penalty given to the batting team.
EXTRAS = {"wides": "w", "noballs": "n", "byes": "b", "legbyes": "l", "penalty": "p"}
# A batter who retires hurt can come back, so their team hasn't lost a wicket.
NOT_A_WICKET = {"retired hurt"}


def download(path=ZIP):
    path.parent.mkdir(exist_ok=True)
    request = urllib.request.Request(SOURCE, headers={"User-Agent": "every-ball-counts"})
    with urllib.request.urlopen(request, timeout=60) as response:
        path.write_bytes(response.read())
    return path


def balls_in(overs):
    """Turns overs into balls. Scorers write nine overs and two balls as 9.2."""
    whole, _, part = str(overs).partition(".")
    return int(whole) * 6 + int(part or 0)


def describe_result(outcome):
    by = outcome.get("by", {})
    if "runs" in by:
        return f"by {by['runs']} run{'s' * (by['runs'] != 1)}"
    if "wickets" in by:
        return f"by {by['wickets']} wicket{'s' * (by['wickets'] != 1)}"
    return "in a super over" if "eliminator" in outcome else ""


def read_match(match_id, data):
    """One match row and its ball rows, or None if there was no result."""
    info = data["info"]
    outcome = info["outcome"]
    innings = [i for i in data["innings"] if not i.get("super_over")]
    winner = outcome.get("winner") or outcome.get("eliminator")
    if not winner or len(innings) != 2:
        return None

    people = info["registry"]["people"]
    first, second = (i["team"] for i in innings)
    target = innings[1]["target"]
    match = {
        "match_id": match_id,
        "date": info["dates"][0],
        "season": int(info["dates"][0][:4]),
        "number": info["event"].get("match_number"),
        "stage": info["event"].get("stage", ""),
        "city": info.get("city") or re.split(r",\s*", info["venue"])[-1],
        "batted_first": first,
        "chased": second,
        "winner": winner,
        "result": describe_result(outcome),
        "super_over": "eliminator" in outcome,
        "rain": outcome.get("method") is not None or balls_in(target["overs"]) != 120,
        "target": target["runs"],
        "target_balls": balls_in(target["overs"]),
    }

    balls = []
    for number, turn in enumerate(innings, 1):
        seq = 0
        for over in turn["overs"]:
            for ball in over["deliveries"]:
                seq += 1
                extras = ball.get("extras", {})
                kind = next((letter for name, letter in EXTRAS.items() if name in extras), "")
                wicket = next(iter(ball.get("wickets", [])), None)
                balls.append({
                    "match_id": match_id,
                    "innings": number,
                    "seq": seq,
                    "over": over["over"],
                    "batter": people[ball["batter"]],
                    "bowler": people[ball["bowler"]],
                    "bat_runs": ball["runs"]["batter"],
                    "extra": kind,
                    "extra_runs": ball["runs"]["extras"],
                    "total": ball["runs"]["total"],
                    "is_boundary": not ball["runs"].get("non_boundary", False),
                    "is_legal": int("wides" not in extras and "noballs" not in extras),
                    "is_wicket": int(bool(wicket) and wicket["kind"] not in NOT_A_WICKET),
                    "out_player": people[wicket["player_out"]] if wicket else None,
                    "out_how": wicket["kind"] if wicket else None,
                })
    return match, balls


def name_players(names):
    """One name per person. Cricsheet spells a few people two ways, and a few people share a name."""
    chosen = {}
    for person, seen in names.items():
        plain = {name: count for name, count in seen.items() if not name.endswith(")")} or seen
        chosen[person] = max(plain, key=lambda name: (plain[name], name))
    shared = Counter(chosen.values())
    taken = Counter()
    for person in sorted(chosen, key=lambda p: -sum(names[p].values())):
        name = chosen[person]
        if shared[name] > 1:
            taken[name] += 1
            if taken[name] > 1:
                chosen[person] = f"{name} ({taken[name]})"
    return chosen


def load(path=ZIP):
    """Loads every match with a result into DuckDB and runs the SQL. Returns the database."""
    matches, balls, names = [], [], defaultdict(Counter)
    with zipfile.ZipFile(path) as archive:
        files = [name for name in archive.namelist() if name.endswith(".json")]
        for file in sorted(files, key=lambda name: int(Path(name).stem)):
            data = json.loads(archive.read(file))
            found = read_match(int(Path(file).stem), data)
            if not found:
                continue
            matches.append(found[0])
            balls.extend(found[1])
            registry = data["info"]["registry"]["people"]
            for team in data["info"]["players"].values():
                for name in team:
                    names[registry[name]][name] += 1

    matches.sort(key=lambda m: (m["date"], m["match_id"]))
    for order, match in enumerate(matches):
        match["match_order"] = order

    db = duckdb.connect()
    for table, rows in {
        "matches": matches,
        "balls": balls,
        "players": [{"player": p, "name": n} for p, n in name_players(names).items()],
    }.items():
        fill(db, table, rows)
    for step in ("balls.sql", "matchups.sql"):
        db.execute((HERE / "sql" / step).read_text(encoding="utf-8"))
    return db


def fill(db, table, rows):
    with tempfile.TemporaryDirectory() as folder:
        scratch = Path(folder) / f"{table}.jsonl"
        scratch.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
        db.execute(f"create or replace table {table} as select * from read_json_auto(?, sample_size=-1)", [str(scratch)])

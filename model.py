"""
The chance of winning after every ball: one model while a team sets a score, one for the chase.

The chase also gets help from a table built out of what usually happens on a single ball. Without
it the model thought 4 from the last ball was a coin toss.
"""
import numpy as np
from scipy.signal import lfilter
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

# The model is tested on every season from this one on, each predicted using only the seasons before it.
FIRST_TESTED = 2021

COLUMNS = ["match_id", "season", "rain", "innings", "seq", "is_last", "total", "is_legal", "is_wicket",
           "score", "wickets_left", "balls_left", "runs_needed", "usual_score", "target", "target_balls", "first_team_won"]


MOST_RUNS = 300


def stage(balls_left):
    """Powerplay, middle overs, the last five overs, the last two. Teams bat differently in each."""
    return np.where(balls_left > 84, 0, np.where(balls_left > 30, 1, np.where(balls_left > 12, 2, 3)))


def depth(wickets_left):
    return np.where(wickets_left >= 6, 0, np.where(wickets_left >= 3, 1, 2))


def what_happens(states, seasons):
    """How often each ball brings 0 to 7 runs, a wicket or an extra, by stage and wickets in hand."""
    rows = np.isin(states["season"], seasons)
    legal, wicket, runs = (states[name][rows].astype(int) for name in ("is_legal", "is_wicket", "total"))
    balls_left = states["balls_left"][rows] + legal
    wickets_left = states["wickets_left"][rows] + wicket
    counts = np.zeros((4, 3, 2, 2, 8))
    np.add.at(counts, (stage(balls_left), depth(wickets_left), legal, wicket, np.minimum(runs, 7)), 1)
    # Some situations have hardly ever happened, so each one also leans on 200 usual balls from its stage.
    usual = counts.sum(axis=1, keepdims=True)
    counts += 200 * usual / usual.sum(axis=(2, 3, 4), keepdims=True)
    return counts / counts.sum(axis=(2, 3, 4), keepdims=True)


def chase_table(states, seasons):
    """
    The chance of getting home from every position, worked back from the last ball:
    table[balls left, wickets left, runs needed]. A tie counts as half a win.
    """
    odds = what_happens(states, seasons)
    table = np.zeros((121, 11, MOST_RUNS + 1))
    table[:, :, 0] = 1
    table[0, :, 1] = table[:, 0, 1] = 0.5

    def after(row, runs):
        return np.concatenate([np.ones(runs), row[:len(row) - runs]])

    for balls in range(1, 121):
        for wickets in range(1, 11):
            extra, legal = odds[int(stage(balls)), int(depth(wickets))]
            chance = np.zeros(MOST_RUNS + 1)
            for runs in range(8):
                chance += legal[0, runs] * after(table[balls - 1, wickets], runs)
                chance += legal[1, runs] * after(table[balls - 1, wickets - 1], runs)
                chance += extra[1, runs] * after(table[balls, wickets - 1], runs)
            # A wide or no-ball leads back to the same ball with fewer runs to get.
            wides = extra[0]
            chance[1:8] += [wides[needed:].sum() for needed in range(1, 8)]
            table[balls, wickets, 1:] = lfilter([1], np.r_[1, -wides[1:]], chance[1:])
    return table


def setting_a_score(score, wickets_left, balls_left, usual_score):
    """How far ahead of a usual innings the batting team is, and what it has left to work with."""
    left = balls_left / 120
    ahead = score - usual_score * (1 - left)
    # Wickets in hand are worth less and less over the last five overs, and nothing after the last ball.
    late = np.minimum(balls_left / 30, 1)
    return np.column_stack([ahead, ahead * (1 - left), wickets_left * left, wickets_left * late, late, left, usual_score])


def chasing(runs_needed, wickets_left, balls_left, usual_score, table):
    """How hard the rest of the chase is: what the table says, and the pace teams usually score at."""
    position = balls_left.astype(int), wickets_left.astype(int), np.minimum(runs_needed, MOST_RUNS).astype(int)
    chance = np.clip(table[position], 0.001, 0.999)
    odds = np.log(chance / (1 - chance))
    behind = (runs_needed - usual_score * balls_left / 120) / np.sqrt(balls_left)
    rate = runs_needed / (balls_left + 6)
    left = balls_left / 120
    pace = np.column_stack([behind, wickets_left, behind * wickets_left / 10, rate, wickets_left * rate, left, runs_needed])
    # The pace matters less and less as the balls run out, so the table decides the finish.
    return np.column_stack([odds, odds * left, left, pace * left[:, None]])


def read_states(db):
    found = db.execute(f"select {', '.join(COLUMNS)} from states order by match_id, innings, seq").fetchnumpy()
    return {name: np.ma.filled(np.ma.asarray(values).astype(float), np.nan) for name, values in found.items()}


def undecided(states, innings):
    """Balls after which this innings was still going."""
    going = (states["innings"] == innings) & (states["balls_left"] > 0) & (states["wickets_left"] > 0)
    return going & ~(states["runs_needed"] <= 0)


def inputs(states, innings, rows, table):
    rest = [states[name][rows] for name in ("wickets_left", "balls_left", "usual_score")]
    if innings == 1:
        return setting_a_score(states["score"][rows], *rest)
    return chasing(states["runs_needed"][rows], *rest, table)


def train(states, seasons):
    """One model per innings, from full-length matches. Both predict the first team winning; a tie is half a win."""
    table = chase_table(states, seasons)
    models = []
    for innings in (1, 2):
        rows = undecided(states, innings) & np.isin(states["season"], seasons)
        rows &= states["rain"] == 0
        known = inputs(states, innings, rows, table)
        won = np.nan_to_num(states["first_team_won"][rows], nan=0.5)
        model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
        # Every ball goes in twice, once as a win and once as a loss, weighted by which one happened.
        models.append(model.fit(np.vstack([known, known]), np.repeat([1, 0], len(won)),
                                logisticregression__sample_weight=np.concatenate([won, 1 - won])))
    return *models, table


def predict(states, trained, rows):
    """The first team's chance after each of these balls. Not a number once the innings is over."""
    chance = np.full(len(rows), np.nan)
    *models, table = trained
    for innings, model in enumerate(models, start=1):
        mine = rows & undecided(states, innings)
        if mine.any():
            chance[mine] = model.predict_proba(inputs(states, innings, mine, table))[:, 1]
    return chance


def every_chance(states):
    """The chance after every ball, always from models that never saw that match's season."""
    seasons = np.unique(states["season"])
    chance = np.full(len(states["season"]), np.nan)
    start_of_chase = np.full(len(states["season"]), np.nan)
    ends_first = (states["innings"] == 1) & (states["is_last"] == 1)
    for season in seasons:
        trained = train(states, seasons[seasons != season])
        _, chase_model, table = trained
        mine = states["season"] == season
        chance = np.where(mine, predict(states, trained, mine), chance)
        # When the first innings ends, what matters is the chase to come.
        for end in np.flatnonzero(ends_first & mine):
            chase = states["target"][end], 10.0, states["target_balls"][end], states["usual_score"][end]
            now = chasing(*(np.array([value]) for value in chase), table)
            start_of_chase[end] = chase_model.predict_proba(now)[0, 1]
    chance[ends_first] = start_of_chase[ends_first]
    over = np.isnan(chance)
    result = np.nan_to_num(states["first_team_won"], nan=0.5)
    return np.where(over, result, chance)


def test_model(states):
    """Predicts each recent season from the ones before it, and counts how often it was right."""
    seasons = np.unique(states["season"])
    tested = seasons[seasons >= FIRST_TESTED]
    counted = (states["rain"] == 0) & ~np.isnan(states["first_team_won"]) & (states["season"] >= FIRST_TESTED)
    chance = np.full(len(counted), np.nan)
    guess = np.full(len(counted), np.nan)
    for season in tested:
        mine = counted & (states["season"] == season)
        past = seasons[seasons < season]
        chance = np.where(mine, predict(states, train(states, past), mine), chance)
        earlier = (states["season"] < season) & (states["is_last"] == 1) & (states["innings"] == 2)
        guess[mine] = np.nanmean(states["first_team_won"][earlier])
    used = ~np.isnan(chance)
    won, match = states["first_team_won"], states["match_id"]

    def right(rows):
        return {"matches": int(rows.sum()), "right": round(float(np.mean((chance[rows] > 0.5) == won[rows])), 3)}

    def when(innings, balls_left):
        # The last ball at which this many balls were left, so wides don't count twice.
        rows = np.flatnonzero(used & (states["innings"] == innings) & (states["balls_left"] == balls_left))
        last = {match[row]: row for row in rows}
        picked = np.zeros(len(used), bool)
        picked[list(last.values())] = True
        return right(picked)

    bands = []
    for low in range(10):
        rows = used & (chance >= low / 10) & (chance < (low + 1) / 10 + (low == 9))
        bands.append({"said": round(float(chance[rows].mean()), 3), "happened": round(float(won[rows].mean()), 3),
                      "balls": int(rows.sum()), "matches": len(np.unique(match[rows]))})
    return {
        "seasons": [int(tested[0]), int(tested[-1])],
        "matches": len(np.unique(match[used])),
        "balls": int(used.sum()),
        "error": round(float(np.mean((chance[used] - won[used]) ** 2)), 4),
        "error_guessing": round(float(np.mean((guess[used] - won[used]) ** 2)), 4),
        "moments": [
            {"when": "Halfway through the first innings", **when(1, 60)},
            {"when": "10 overs into the chase", **when(2, 60)},
            {"when": "5 overs left in the chase", **when(2, 30)},
            {"when": "2 overs left in the chase", **when(2, 12)},
            {"when": "1 over left in the chase", **when(2, 6)},
        ],
        "bands": bands,
    }

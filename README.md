# Every Ball Counts

**[Open the page](https://kaustubhk28.github.io/every-ball-counts/)**

Pick an IPL match since 2008 and watch each team's chance of winning move with every ball. You can also look up any batter against any bowler.

[![Punjab needing 10 from 15 balls against Rajasthan in 2021, a match they lost](preview.png)](https://kaustubhk28.github.io/every-ball-counts/)

## How it works

```
Cricsheet's match files  ->  load.py + sql/  ->  model.py  ->  build.py  ->  a static page
  one JSON per match         DuckDB tables       win chance     JSON files     GitHub Pages
```

1. **[load.py](load.py)** reads every match into DuckDB. **[sql/balls.sql](sql/balls.sql)** works out the score, wickets, balls left and runs needed after each ball, and **[sql/matchups.sql](sql/matchups.sql)** adds up every batter against every bowler.
2. **[model.py](model.py)** gives the chance of winning after every ball.
3. **[build.py](build.py)** writes the files the page reads. There's no server or database to keep running.
4. **[publish.yml](.github/workflows/publish.yml)** fetches new matches every morning from March to June, then rebuilds, tests and publishes the page. If anything fails, the page that's already online stays up.

## The model

There are two logistic regressions, one for each innings. They know the score, wickets, balls left and how high-scoring the league has been over the last 60 matches.

The chase model also gets a second opinion: a table of the chance of getting home from every position, worked back from the last ball using how often each ball brings a dot, a single, a six, a wicket and so on. Without it, the model called 4 from the last ball a coin toss. Teams have really done it about a third of the time.

I chose the model using the 2013 to 2020 seasons, then tested it on the 412 matches from 2021 to 2026 that had a full 20 overs and a winner. Each season was predicted using only the seasons before it.

| Moment | Right winner | Matches still undecided |
| --- | --- | --- |
| Halfway through the first innings | 67% | 412 |
| 10 overs into the chase | 80% | 405 |
| 5 overs left in the chase | 87% | 387 |
| 2 overs left in the chase | 90% | 313 |
| 1 over left in the chase | 88% | 240 |

Its average squared error is 0.177. Always giving the first team its usual share of wins scores 0.250.

What it doesn't know: who's batting or bowling, the pitch, the dew and the toss. Matches changed by rain are rougher, because it only learned from full ones.

Each replay uses a model trained without that match's season, so it can't already know the ending.

## Run it

You need Python 3.12 or newer.

```
pip install -r requirements.txt
python build.py            # add --fresh to fetch the latest matches
python -m pytest
python -m http.server      # then open http://localhost:8000
```

The tests check that every innings adds up to its official score, that a harder chase is never likelier to succeed, and that no replay is affected by its own season's results.

## Credits

Match data comes from [Cricsheet](https://cricsheet.org/), under the [ODC Attribution License](https://opendatacommons.org/licenses/by/1-0/). The typeface is [Archivo](https://github.com/Omnibus-Type/Archivo), under the [SIL Open Font License](fonts/OFL.txt). This project isn't connected with the IPL or any team.

-- Every batter against every bowler they've faced. Wides don't count as balls faced,
-- and run outs don't count for the bowler.
create or replace table matchups as
select
    batter,
    bowler,
    sum(case when extra <> 'w' then 1 else 0 end)::int as balls,
    sum(bat_runs)::int as runs,
    sum(case when bat_runs = 4 and is_boundary then 1 else 0 end)::int as fours,
    sum(case when bat_runs = 6 and is_boundary then 1 else 0 end)::int as sixes,
    sum(case when extra <> 'w' and bat_runs = 0 then 1 else 0 end)::int as dots,
    sum(case when out_player = batter and out_how in
        ('caught', 'bowled', 'lbw', 'stumped', 'caught and bowled', 'hit wicket') then 1 else 0 end)::int as outs
from balls
group by batter, bowler
having balls > 0
order by batter, bowler;

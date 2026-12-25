-- The state of the match after every ball, and what the model knows at that moment.
create or replace table states as
with running as (
    select
        b.*,
        sum(b.total) over so_far as score,
        sum(b.is_wicket) over so_far as wickets,
        sum(b.is_legal) over so_far as balls_bowled,
        row_number() over (partition by b.match_id, b.innings order by b.seq desc) = 1 as is_last
    from balls b
    window so_far as (partition by b.match_id, b.innings order by b.seq)
),

-- How high-scoring the league was just before this match: the average full first innings
-- over the 60 matches before it. Scores have risen a lot since 2008.
first_innings as (
    select m.match_id, m.date, m.match_order, r.score
    from matches m
    join running r on r.match_id = m.match_id and r.innings = 1 and r.is_last
    where not m.rain
),
level as (
    select
        m.match_id,
        coalesce(avg(f.score), 160) as usual_score
    from matches m
    left join first_innings f on f.match_order between m.match_order - 60 and m.match_order - 1
    group by m.match_id
)

select
    r.match_id,
    m.season,
    m.rain,
    r.innings,
    r.seq,
    r.is_last,
    r.total,
    r.is_legal,
    r.is_wicket,
    r.score,
    10 - r.wickets as wickets_left,
    greatest(case when r.innings = 1 then 120 else m.target_balls end - r.balls_bowled, 0) as balls_left,
    case when r.innings = 2 then m.target - r.score end as runs_needed,
    l.usual_score,
    m.target,
    m.target_balls,
    -- A tie was settled by a super over, so neither side won it over the 40 overs.
    case when m.super_over then null when m.winner = m.batted_first then 1 else 0 end as first_team_won
from running r
join matches m using (match_id)
join level l using (match_id)
order by m.match_order, r.innings, r.seq;

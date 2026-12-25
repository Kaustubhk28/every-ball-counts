// Replays a match ball by ball and looks up batters against bowlers.
// The numbers are worked out beforehand by build.py; this page only shows them.
(async function () {
  'use strict';

  const $ = (id) => document.getElementById(id);
  // New matches can arrive any day, so the index is always fetched fresh and the rest is tied to it.
  let version = '';
  const load = async (name) => {
    const response = await fetch(`data/${name}.json${version}`, version ? {} : { cache: 'no-cache' });
    if (!response.ok) throw new Error(`data/${name}.json: ${response.status}`);
    return response.json();
  };

  function make(tag, attributes = {}, ...children) {
    const svg = ['svg', 'g', 'path', 'line', 'circle', 'text', 'rect', 'clipPath', 'defs'].includes(tag);
    const node = svg ? document.createElementNS('http://www.w3.org/2000/svg', tag) : document.createElement(tag);
    for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
    node.append(...children);
    return node;
  }

  const plural = (count, word) => `${count.toLocaleString('en-US')} ${word}${count === 1 ? '' : 's'}`;
  const percent = (chance) => (chance > 0 && chance < 0.01 ? 'under 1%' : chance > 0.99 && chance < 1 ? 'over 99%' : `${Math.round(chance * 100)}%`);
  const nice = (date, options) => new Date(`${date}T12:00:00Z`).toLocaleDateString('en-US', { timeZone: 'UTC', ...options });

  // Teams are known by their place, or for a few by their first word.
  const short = (team) => ({ 'Royal Challengers Bangalore': 'Bangalore', 'Royal Challengers Bengaluru': 'Bengaluru', 'Sunrisers Hyderabad': 'Hyderabad', 'Kings XI Punjab': 'Punjab' })[team]
    ?? (team.startsWith('Rising Pune') ? 'Pune' : team.split(' ')[0]);

  let index;
  try {
    index = await load('index');
  } catch {
    $('situation').textContent = 'The match data didn’t load. Refresh the page to try again.';
    return;
  }
  const { players, matches, comebacks, model } = index;
  version = `?balls=${index.balls}`;
  const byId = new Map(matches.map((match) => [match.id, match]));

  // ---------- One match ----------

  let match; // from the index
  let balls = []; // every ball of both innings, with the state of the match after it
  let at = 0;
  let playing;
  let opening = 0;

  function readBalls(innings, { target, balls: allowed }) {
    const found = [];
    let before = 0.5;
    innings.forEach(({ overs, balls: bowled }, turn) => {
      let [score, wickets, legal, over, inOver] = [0, 0, 0, -1, 0];
      bowled.forEach(([batter, bowler, runs, extra, chance, out, how], i) => {
        if (i === overs[over + 1]) [over, inOver] = [over + 1, 0];
        const kind = extra ? extra[0] : '';
        const total = runs + (extra ? Number(extra.slice(1)) : 0);
        const counts = kind !== 'w' && kind !== 'n';
        const label = `${over}.${inOver + 1}`;
        score += total;
        legal += counts;
        inOver += counts;
        if (how && how !== 'retired hurt') wickets += 1;
        const ball = {
          turn, over, label, score, wickets, runs, kind, total, how, before,
          batter: players[batter], bowler: players[bowler], out: players[out],
          left: Math.max(0, (turn ? allowed : 120) - legal), needed: turn ? target - score : null,
          chance: chance / 1000, last: i === bowled.length - 1,
        };
        found.push(ball);
        before = ball.chance;
      });
    });
    return found;
  }

  const tally = (score, wickets) => (Number(wickets) === 10 ? `${score} all out` : `${score}/${wickets}`);
  const mark = ({ how, kind, runs, total }) => {
    if (how && how !== 'retired hurt') return 'W';
    if (kind) return `${total}${{ w: 'wd', n: 'nb', b: 'b', l: 'lb', p: 'pen' }[kind]}`;
    return runs ? String(runs) : '•';
  };

  function tell({ how, out, batter, bowler, kind, runs, total }) {
    if (how) {
      return {
        bowled: `${out} bowled by ${bowler}`, lbw: `${out} lbw to ${bowler}`, stumped: `${out} stumped off ${bowler}`,
        caught: `${out} caught off ${bowler}`, 'caught and bowled': `${out} caught and bowled by ${bowler}`,
        'hit wicket': `${out} hit wicket off ${bowler}`,
      }[how] ?? `${out} ${how}`;
    }
    if (kind === 'w') return `${plural(total, 'wide')} from ${bowler}`;
    if (kind === 'n') return `No-ball from ${bowler}, ${plural(total, 'run')}`;
    if (runs === 6) return `${batter} hits ${bowler} for six`;
    if (runs === 4) return `${batter} hits ${bowler} for four`;
    if (total) return `${plural(total, 'run')} off ${bowler}`;
    return `Dot ball from ${bowler} to ${batter}`;
  }

  async function open(id, start) {
    stop();
    const mine = ++opening;
    const next = byId.get(id);
    let season;
    try {
      season = await (open.seasons[next.season] ??= load(next.season));
    } catch {
      delete open.seasons[next.season];
      if (mine === opening) $('note').textContent = 'That season didn’t load. Pick the match again to retry.';
      return;
    }
    if (mine !== opening) return;
    match = next;
    balls = readBalls(season[id], match);
    if (Number($('season').value) !== match.season || !$('match').options.length) listMatches(match.season);
    $('match').value = String(id);
    $('ball').max = balls.length - 1;
    $('first-name').textContent = short(match.first);
    $('second-name').textContent = short(match.second);
    for (const button of $('comebacks').querySelectorAll('button')) button.setAttribute('aria-pressed', String(Number(button.dataset.id) === id));
    history.replaceState(null, '', `#${id}`);
    drawChart();
    listMoments();
    fillTable();
    go(start ?? balls.length - 1);
  }
  open.seasons = {};

  function go(to) {
    at = Math.max(0, Math.min(balls.length - 1, to));
    const ball = balls[at];
    const done = at === balls.length - 1;
    const batting = short(ball.turn ? match.second : match.first);
    const score = `${batting} ${tally(ball.score, ball.wickets)}`;

    $('situation').textContent = done
      ? `${match.winner} won ${match.result}`
      : ball.turn ? `${score}, need ${ball.needed} from ${plural(ball.left, 'ball')}` : `${score} after ${ball.label} overs`;
    $('facing').textContent = done
      ? `${short(match.first)} ${tally(...match.scores[0].split('/'))}, ${short(match.second)} ${tally(...match.scores[1].split('/'))}. ${tell(ball)}.`
      : `${tell(ball)}.`;

    const settled = done ? Number(match.winner === match.first) : ball.chance;
    $('first-chance').textContent = percent(settled);
    $('second-chance').textContent = percent(1 - settled);
    $('split').style.width = `${settled * 100}%`;

    const over = balls.filter((other, i) => i <= at && other.turn === ball.turn && other.over === ball.over);
    $('over').replaceChildren(...over.map((one) => {
      const text = mark(one);
      return make('li', { class: text === 'W' ? 'wicket' : one.runs === 6 ? 'six' : one.runs === 4 ? 'four' : '', title: tell(one) }, text);
    }));
    $('over').setAttribute('aria-label', `Over ${ball.over + 1} so far`);

    $('ball').value = at;
    $('ball').setAttribute('aria-valuetext', `${batting}, over ${ball.label}, ${ball.score} for ${ball.wickets}. ${short(match.first)} ${percent(ball.chance)}.`);
    chart.point?.(at);
  }

  function stop() {
    clearTimeout(playing);
    playing = undefined;
    $('play').textContent = 'Play';
  }

  function play() {
    if (playing) return stop();
    if (at === balls.length - 1) go(0);
    $('play').textContent = 'Pause';
    // The last two overs run slower, because that's where matches are won.
    const step = () => {
      go(at + 1);
      if (at === balls.length - 1) return stop();
      playing = setTimeout(step, balls.length - at <= 14 ? 750 : 110);
    };
    playing = setTimeout(step, 110);
  }

  // ---------- The chart ----------

  const chart = {};

  function drawChart() {
    const box = $('chart');
    const width = box.clientWidth;
    const small = width < 560;
    const height = small ? 250 : 330;
    const pad = { top: 26, right: 12, bottom: 28, left: 42 };
    const x = (i) => pad.left + ((width - pad.left - pad.right) * i) / (balls.length - 1);
    const y = (chance) => pad.top + (height - pad.top - pad.bottom) * (1 - chance);
    const half = y(0.5);
    const turn = balls.findIndex((ball) => ball.turn === 1);

    const svg = make('svg', { viewBox: `0 0 ${width} ${height}`, width, height, 'aria-hidden': 'true' });
    const add = (tag, attributes, ...children) => svg.appendChild(make(tag, attributes, ...children));
    add('defs', {},
      make('clipPath', { id: 'above' }, make('rect', { x: 0, y: 0, width, height: half })),
      make('clipPath', { id: 'below' }, make('rect', { x: 0, y: half, width, height: height - half })));

    for (const chance of [0, 0.25, 0.5, 0.75, 1]) {
      add('line', { class: chance === 0.5 ? 'even' : 'grid', x1: pad.left, x2: width - pad.right, y1: y(chance), y2: y(chance) });
      if (chance !== 0.25 && chance !== 0.75) {
        const said = chance === 0.5 ? '50%' : '100%';
        add('text', { class: 'tick', x: pad.left - 8, y: y(chance) + 4, 'text-anchor': 'end' }, said);
        // The top belongs to one team and the bottom to the other.
        if (chance !== 0.5) add('rect', { class: `key ${chance ? 'first' : 'second'}`, x: pad.left - 18, y: y(chance) + (chance ? 9 : -19), width: 10, height: 10, rx: 2 });
      }
    }

    // An innings only shows as long as it really was.
    balls.forEach((ball, i) => {
      const starts = i > 0 && balls[i - 1].turn === ball.turn && balls[i - 1].over !== ball.over;
      if (starts && ball.over % (small ? 10 : 5) === 0) add('text', { class: 'tick', x: x(i), y: height - 8, 'text-anchor': 'middle' }, String(ball.over));
    });
    add('line', { class: 'break', x1: x(turn - 0.5), x2: x(turn - 0.5), y1: 6, y2: height - pad.bottom });
    add('text', { class: 'innings', x: pad.left, y: 16 }, `${short(match.first)} batting`);
    add('text', { class: 'innings', x: x(turn - 0.5) + 8, y: 16 }, `${short(match.second)} chasing`);

    const line = balls.map((ball, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)} ${y(ball.chance).toFixed(1)}`).join('');
    const area = `${line}L${x(balls.length - 1)} ${half}L${x(0)} ${half}Z`;
    for (const [side, team] of [['above', 'first'], ['below', 'second']]) {
      const part = add('g', { 'clip-path': `url(#${side})`, class: team });
      part.append(make('path', { class: 'area', d: area }), make('path', { class: 'line', d: line }));
    }
    const later = add('rect', { class: 'later', y: pad.top - 4, height: height - pad.top - pad.bottom + 8 });
    balls.forEach((ball, i) => {
      if (ball.how && ball.how !== 'retired hurt') add('circle', { class: 'fell', cx: x(i), cy: y(ball.chance), r: small ? 3 : 4 });
    });
    const rule = add('line', { class: 'rule', y1: pad.top - 4, y2: height - pad.bottom + 4 });
    const dot = add('circle', { class: 'dot', r: 6 });

    chart.point = (i) => {
      for (const end of ['x1', 'x2']) rule.setAttribute(end, x(i));
      dot.setAttribute('cx', x(i));
      dot.setAttribute('cy', y(balls[i].chance));
      dot.setAttribute('class', `dot ${balls[i].chance >= 0.5 ? 'first' : 'second'}`);
      later.setAttribute('x', x(i));
      later.setAttribute('width', Math.max(0, width - pad.right - x(i) + 4));
    };
    chart.ballAt = (left) => Math.round(((left - pad.left) / (width - pad.left - pad.right)) * (balls.length - 1));
    box.replaceChildren(svg);

    $('note').textContent = [
      'Circles are wickets.',
      match.rain ? 'Rain changed this match, so the chance is rougher than usual.' : '',
      match.result === 'in a super over' ? 'The scores finished level, so it ends at 50%. A super over decided it.' : '',
    ].filter(Boolean).join(' ');
  }

  // ---------- What happened ----------

  function listMoments() {
    const swings = balls
      .map((ball, i) => ({ ball, i, swing: ball.chance - ball.before }))
      // The first innings ends with a switch from one model to the other, not with a big ball.
      .filter(({ ball }) => !(ball.turn === 0 && ball.last))
      .sort((a, b) => Math.abs(b.swing) - Math.abs(a.swing))
      .slice(0, 5)
      .sort((a, b) => a.i - b.i);
    $('moments').replaceChildren(...swings.map(({ ball, i, swing }) => {
      const helped = swing > 0 ? match.first : match.second;
      const [from, to] = swing > 0 ? [ball.before, ball.chance] : [1 - ball.before, 1 - ball.chance];
      const button = make('button', { type: 'button' },
        make('span', { class: 'when' }, `${short(ball.turn ? match.second : match.first)} ${ball.label}`),
        make('span', {}, tell(ball)),
        make('span', { class: 'swing' }, make('i', { class: `swatch ${swing > 0 ? 'first' : 'second'}` }), `${short(helped)} ${percent(from)} to ${percent(to)}`));
      button.addEventListener('click', () => { stop(); go(i); $('replay').scrollIntoView({ block: 'start' }); });
      return make('li', {}, button);
    }));
  }

  function fillTable() {
    const row = (cells, tag = 'td') => make('tr', {}, ...cells.map((cell) => make(tag, tag === 'th' ? { scope: 'col' } : {}, String(cell))));
    const ends = balls.filter((ball, i) => i === balls.length - 1 || balls[i + 1].over !== ball.over || balls[i + 1].turn !== ball.turn);
    const body = ends.map((end) => {
      const over = balls.filter((ball) => ball.turn === end.turn && ball.over === end.over);
      return row([short(end.turn ? match.second : match.first), end.over + 1, end.bowler, over.map(mark).join(' '), tally(end.score, end.wickets), percent(end.chance)]);
    });
    $('table').replaceChildren(
      make('thead', {}, row(['Batting', 'Over', 'Bowler', 'Balls', 'Score', `${short(match.first)}’s chance`], 'th')),
      make('tbody', {}, ...body));
  }

  // ---------- Choosing a match ----------

  function listMatches(season) {
    $('season').value = String(season);
    $('match').replaceChildren(...matches.filter((one) => one.season === season).map((one) => new Option(
      `${nice(one.date, { month: 'short', day: 'numeric' })}: ${one.first} v ${one.second}${one.stage ? ` (${one.stage})` : ''}`, one.id)));
  }

  const seasons = [...new Set(matches.map((one) => one.season))].sort((a, b) => b - a);
  $('season').append(...seasons.map((season) => new Option(season, season)));
  $('season').addEventListener('change', () => {
    const season = Number($('season').value);
    listMatches(season);
    // The final is the best way into a season.
    const all = matches.filter((one) => one.season === season);
    open((all.find((one) => one.stage === 'Final') ?? all.at(-1)).id);
  });
  $('match').addEventListener('change', () => open(Number($('match').value)));
  $('play').addEventListener('click', play);
  $('ball').addEventListener('input', () => { stop(); go(Number($('ball').value)); });

  const scrub = (event) => {
    if (event.pointerType !== 'mouse' && event.type === 'pointermove' && !event.buttons) return;
    if (playing && event.type === 'pointermove') return;
    stop();
    go(chart.ballAt(event.clientX - $('chart').getBoundingClientRect().left));
  };
  $('chart').addEventListener('pointerdown', scrub);
  $('chart').addEventListener('pointermove', scrub);

  $('comebacks').append(...comebacks.map((one) => {
    const { winner, first, second, season } = byId.get(one.id);
    const button = make('button', { type: 'button', 'data-id': one.id, 'aria-pressed': 'false' },
      make('strong', {}, `${(one.chance * 100).toFixed(1)}%`),
      make('span', {}, `${short(winner)} beat ${short(winner === first ? second : first)}, ${season}`),
      make('span', { class: 'soft' }, one.story));
    button.addEventListener('click', () => { openComeback(one); $('replay').scrollIntoView({ block: 'start' }); });
    return make('li', {}, button);
  }));

  // Starts just after the ball that left the winner in the worst place.
  async function openComeback({ id, innings, ball }) {
    const found = await (open.seasons[byId.get(id).season] ??= load(byId.get(id).season)).catch(() => null);
    await open(id, found ? (innings === 2 ? found[id][0].balls.length : 0) + ball - 1 : undefined);
  }

  let width = 0;
  new ResizeObserver(() => {
    if (!match || $('chart').clientWidth === width) return;
    width = $('chart').clientWidth;
    drawChart();
    chart.point(at);
  }).observe($('chart'));

  // ---------- Batter against bowler ----------

  let faced; // [batter, bowler, balls, runs, fours, sixes, dots, outs]
  const plain = (text) => text.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();
  const sum = (rows, column) => rows.reduce((total, row) => total + row[column], 0);
  const rate = (rows) => (100 * sum(rows, 3)) / sum(rows, 2);

  // Finds a player from a full name or a surname, preferring whoever has played most.
  function findPlayer(typed, column) {
    const wanted = plain(typed);
    if (!wanted) return undefined;
    const seen = new Map();
    for (const row of faced) seen.set(row[column], (seen.get(row[column]) ?? 0) + row[2]);
    const fits = (test) => [...seen].filter(([player]) => test(plain(players[player]))).sort((a, b) => b[1] - a[1])[0]?.[0];
    return fits((name) => name === wanted) ?? fits((name) => name.split(' ').includes(wanted)) ?? fits((name) => name.includes(wanted));
  }

  function showDuel(batter, bowler) {
    $('batter').value = players[batter];
    $('bowler').value = players[bowler];
    const met = faced.find((row) => row[0] === batter && row[1] === bowler);
    const off = faced.filter((row) => row[0] === batter && row !== met);
    const against = faced.filter((row) => row[1] === bowler && row !== met);
    const [bat, bowl] = [players[batter], players[bowler]];

    const parts = [];
    if (!met) {
      parts.push(make('p', { class: 'now' }, `${bat} has never faced ${bowl} in the IPL.`));
    } else {
      const [, , count, runs, fours, sixes, dots, outs] = met;
      parts.push(make('p', { class: 'now' }, `${plural(runs, 'run')} from ${plural(count, 'ball')}, out ${outs === 0 ? 'never' : outs === 1 ? 'once' : outs === 2 ? 'twice' : `${outs} times`}`));
      parts.push(make('p', { class: 'soft' }, `${plural(fours, 'four')}, ${plural(sixes, 'six').replace('sixs', 'sixes')} and ${plural(dots, 'dot ball')}.${count < 30 ? ' That’s under 30 balls, so don’t read much into it.' : ''}`));
      const bars = [[`${bat} against ${bowl}`, rate([met]), true]];
      if (off.length && sum(off, 2)) bars.push([`${bat} against everyone else`, rate(off)]);
      if (against.length && sum(against, 2)) bars.push([`Everyone else against ${bowl}`, rate(against)]);
      const most = Math.max(...bars.map((bar) => bar[1]), 1);
      parts.push(make('h3', {}, 'Runs per 100 balls'));
      parts.push(make('dl', { class: 'bars' }, ...bars.map(([label, value, main]) => {
        const bar = make('i', { class: main ? 'main' : '' });
        bar.style.width = `${(82 * value) / most}%`;
        return make('div', {}, make('dt', {}, label), make('dd', {}, bar, String(Math.round(value))));
      })));
    }

    const lists = make('div', { class: 'lists' });
    const listOf = (title, rows, column, say) => {
      const list = make('ol');
      for (const row of rows) {
        const button = make('button', { type: 'button' }, make('span', {}, players[row[column]]), make('span', { class: 'soft' }, say(row)));
        button.addEventListener('click', () => (column ? showDuel(batter, row[1]) : showDuel(row[0], bowler)));
        list.append(make('li', {}, button));
      }
      if (rows.length) lists.append(make('div', {}, make('h3', {}, title), list));
    };
    const outs = (row) => `${plural(row[7], 'wicket')}, ${plural(row[2], 'ball')}`;
    const runsOff = (row) => `${plural(row[3], 'run')}, ${plural(row[2], 'ball')}`;
    const top = (column, player, by) => faced.filter((row) => row[column] === player && row[by]).sort((a, b) => b[by] - a[by] || a[2] - b[2]).slice(0, 5);
    listOf(`Who gets ${bat} out most`, top(0, batter, 7), 1, outs);
    listOf(`Who ${bat} scores most off`, top(0, batter, 3), 1, runsOff);
    listOf(`Who ${bowl} gets out most`, top(1, bowler, 7), 0, outs);
    listOf(`Who scores most off ${bowl}`, top(1, bowler, 3), 0, runsOff);
    $('duel').replaceChildren(make('div', {}, ...parts), lists);
  }

  async function startDuels() {
    try {
      faced = await load('matchups');
    } catch {
      $('duel').textContent = 'The matchups didn’t load. Refresh the page to try again.';
      return;
    }
    const names = (column) => [...new Set(faced.map((row) => row[column]))].map((player) => new Option(players[player]));
    $('batters').append(...names(0));
    $('bowlers').append(...names(1));
    const choose = () => {
      const [batter, bowler] = [findPlayer($('batter').value, 0), findPlayer($('bowler').value, 1)];
      if (batter !== undefined && bowler !== undefined) return showDuel(batter, bowler);
      const missing = batter === undefined ? ['batter', $('batter').value] : ['bowler', $('bowler').value];
      $('duel').replaceChildren(make('p', { class: 'now' }, missing[1] ? `No ${missing[0]} called “${missing[1]}”.` : `Type a ${missing[0]}’s name.`),
        make('p', { class: 'soft' }, 'Names are as they appear on scorecards, so try just the surname.'));
    };
    for (const id of ['batter', 'bowler']) {
      $(id).addEventListener('change', choose);
      $(id).addEventListener('focus', () => $(id).select());
    }
    const regulars = faced.filter((row) => row[2] >= 60);
    $('shuffle').addEventListener('click', () => {
      const [batter, bowler] = regulars[Math.floor(Math.random() * regulars.length)];
      showDuel(batter, bowler);
    });
    showDuel(findPlayer('V Kohli', 0), findPlayer('JJ Bumrah', 1));
  }

  // ---------- How good the model is ----------

  function showTrust() {
    const [from, to] = model.seasons;
    const chase = model.moments.find((one) => one.when === '10 overs into the chase');
    $('trust-summary').textContent = `I tested it on ${model.matches} matches from ${from} to ${to}, using only earlier seasons to train it each time. Halfway through a chase, it picked the right winner ${Math.round(chase.right * 100)}% of the time.`;
    $('trust-table').append(
      make('thead', {}, make('tr', {}, make('th', { scope: 'col' }, 'Moment'), make('th', { scope: 'col' }, 'Right winner'), make('th', { scope: 'col' }, 'Matches'))),
      make('tbody', {}, ...model.moments.map((one) => make('tr', {}, make('th', { scope: 'row' }, one.when), make('td', {}, `${Math.round(one.right * 100)}%`), make('td', {}, String(one.matches))))));

    const [size, pad] = [340, 44];
    const place = (value) => pad + (size - pad - 12) * value;
    const down = (value) => size - place(value);
    const svg = make('svg', { viewBox: `0 0 ${size} ${size}`, role: 'img', 'aria-label': `What the model said against what happened: ${model.bands.map((band) => `${percent(band.said)} and ${percent(band.happened)}`).join(', ')}` });
    for (const value of [0, 0.5, 1]) {
      svg.append(make('line', { class: 'grid', x1: place(0), x2: place(1), y1: down(value), y2: down(value) }),
        make('text', { class: 'tick', x: place(0) - 8, y: down(value) + 4, 'text-anchor': 'end' }, `${value * 100}%`),
        make('text', { class: 'tick', x: place(value), y: size - 22, 'text-anchor': value === 1 ? 'end' : 'middle' }, `${value * 100}%`));
    }
    svg.append(make('line', { class: 'even', x1: place(0), y1: down(0), x2: place(1), y2: down(1) }),
      make('text', { class: 'tick', x: place(0.5), y: size - 4, 'text-anchor': 'middle' }, 'Chance it gave the team batting first'),
      make('text', { class: 'tick', x: place(0) + 6, y: down(1) + 16 }, 'How often that team won'));
    for (const band of model.bands) {
      const dot = make('circle', { class: 'band', cx: place(band.said), cy: down(band.happened), r: 6 });
      dot.append(document.createElementNS('http://www.w3.org/2000/svg', 'title'));
      dot.firstChild.textContent = `Said ${percent(band.said)}, won ${percent(band.happened)} of the time (${band.balls.toLocaleString('en-US')} balls from ${band.matches} matches)`;
      svg.append(dot);
    }
    $('trust-chart').append(svg);
  }

  const latest = matches.at(-1).date;
  $('source').append('Data from ', make('a', { href: 'https://cricsheet.org/' }, 'Cricsheet'), ', used under the ',
    make('a', { href: 'https://opendatacommons.org/licenses/by/1-0/' }, 'ODC Attribution License'),
    `. ${plural(matches.length, 'match').replace('matchs', 'matches')} and ${plural(index.balls, 'ball')}, up to ${nice(latest, { dateStyle: 'long' })}. Matches without a result are left out.`);
  showTrust();
  startDuels();
  const asked = Number(location.hash.slice(1));
  if (byId.has(asked)) open(asked);
  else openComeback(comebacks[0]);
})();

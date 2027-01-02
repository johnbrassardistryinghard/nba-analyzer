/* Season simulation core for the trade machine: a port of nba.model.sim.simulate.
   T = {teams: [{team, conf, w, l, rating, sd, adjEnd?}], sched: [[homeIdx, awayIdx, week?, adjH?, adjA?], ...remaining
        games], cfg: {coef, hca, seed, sd?, drift?, step?}}. deltas = {team: rating change}. Each sim draws a "true" rating
   ~ Normal(rating + delta, sd), plays the remaining schedule (p_home = 0.5 + coef * (rh - ra + hca), clipped
   to [0.02, 0.98]; with cfg.sd: Phi((rh - ra + hca) / cfg.sd), the Games page formula), seeds each conference (top 6 in, 7-10 play-in), plays the bracket (best of 7, home court
   to the better record) and the Finals. Every sim makes the same number of random draws whatever the ratings,
   so two runs with the same seed use common random numbers: before/after differ only by the trade.
   Sim v2 (sim.py): with cfg.drift each team's rating also walks a step a week (drift * sqrt(step) * normal), a game
   in week k uses rating + walk_k + its adjustment (adjH / adjA: injured players out until their return date), and
   the playoffs use rating + walk one step past the last week + adjEnd.
   Shared by trade.html and tests/test_trade.py (run in node). */
(function (root) {
  function mulberry32(a) {
    return function () {
      a |= 0; a = (a + 0x6D2B79F5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function simulate(T, deltas, nSims) {
    const teams = T.teams, n = teams.length, cfg = T.cfg, sched = T.sched;
    const rand = mulberry32(cfg.seed >>> 0);
    const normal = () => {                       // Box-Muller (one value per call keeps the draw count fixed)
      const u = Math.max(rand(), 1e-12), v = rand();
      return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v);
    };
    const erf = x => {                          // Abramowitz-Stegun 7.1.26 (|error| < 1.5e-7)
      const s = x < 0 ? -1 : 1, z = Math.abs(x), t = 1 / (1 + 0.3275911 * z);
      const y = 1 - ((((1.061405429 * t - 1.453152027) * t + 1.421413741) * t - 0.284496736) * t + 0.254829592) *
        t * Math.exp(-z * z);
      return s * y;
    };
    const pHome = cfg.sd
      ? (rh, ra) => 0.5 * (1 + erf((rh - ra + cfg.hca) / (cfg.sd * Math.SQRT2)))
      : (rh, ra) => Math.min(0.98, Math.max(0.02, 0.5 + cfg.coef * (rh - ra + cfg.hca)));
    const play = (rh, ra) => rand() < pHome(rh, ra);                       // true = home wins
    const series = (rHi, rLo) => {                                         // 2-2-1-1-1, all 7 drawn
      let w = 0;
      for (const h of [1, 1, 0, 0, 1, 0, 1]) w += h ? (play(rHi, rLo) ? 1 : 0) : (play(rLo, rHi) ? 0 : 1);
      return w >= 4;
    };
    const base = teams.map(t => t.rating + ((deltas && deltas[t.team]) || 0));
    const drift = cfg.drift || 0, dstep = drift * Math.sqrt(cfg.step || 7);
    const nW = sched.reduce((m, g) => Math.max(m, (g[2] || 0) + 1), 1), W1 = nW + 1;
    const walk = new Float64Array(n * W1);
    const adjEnd = teams.map(t => t.adjEnd || 0);
    const confs = ["East", "West"].map(c => teams.map((t, i) => t.conf === c ? i : -1).filter(i => i >= 0));
    const acc = {w: new Float64Array(n), playoff: new Float64Array(n), top6: new Float64Array(n),
                 playin: new Float64Array(n), finals: new Float64Array(n), title: new Float64Array(n),
                 seed: new Float64Array(n)};
    const tru = new Float64Array(n), wins = new Float64Array(n), tb = new Float64Array(n);
    for (let s = 0; s < nSims; s++) {
      for (let i = 0; i < n; i++) { tru[i] = base[i] + normal() * teams[i].sd; wins[i] = teams[i].w; }
      if (drift > 0) {
        for (let i = 0; i < n; i++) for (let k = 1; k < W1; k++) walk[i * W1 + k] = walk[i * W1 + k - 1] + dstep * normal();
      }
      for (let g = 0; g < sched.length; g++) {
        const row = sched[g], h = row[0], a = row[1], k = row[2] || 0;
        const rh = tru[h] + walk[h * W1 + k] + (row[3] || 0), ra = tru[a] + walk[a * W1 + k] + (row[4] || 0);
        if (play(rh, ra)) wins[h]++; else wins[a]++;
      }
      for (let i = 0; i < n; i++) tru[i] += walk[i * W1 + nW] + adjEnd[i];          // playoff strength
      for (let i = 0; i < n; i++) { tb[i] = wins[i] + rand() * 0.01; acc.w[i] += wins[i]; }
      const champs = [];
      for (const members of confs) {
        const order = members.slice().sort((x, y) => tb[y] - tb[x]);
        order.forEach((i, k) => {
          acc.seed[i] += k + 1;
          if (k < 6) { acc.playoff[i]++; acc.top6[i]++; } else if (k < 10) acc.playin[i]++;
        });
        const [s7, s8, s9, s10] = [order[6], order[7], order[8], order[9]];
        const g78 = play(tru[s7], tru[s8]);
        const seven = g78 ? s7 : s8, loser78 = g78 ? s8 : s7;
        const w910 = play(tru[s9], tru[s10]) ? s9 : s10;
        const eight = play(tru[loser78], tru[w910]) ? loser78 : w910;
        acc.playoff[seven]++; acc.playoff[eight]++;
        let alive = [order[0], eight, order[3], order[4], order[1], seven, order[2], order[5]];
        for (let r = 0; r < 3; r++) {
          const next = [];
          for (let k = 0; k < alive.length; k += 2) {
            const hiBetter = tb[alive[k]] >= tb[alive[k + 1]];
            const top = hiBetter ? alive[k] : alive[k + 1], bot = hiBetter ? alive[k + 1] : alive[k];
            next.push(series(tru[top], tru[bot]) ? top : bot);
          }
          alive = next;
        }
        acc.finals[alive[0]]++;
        champs.push(alive[0]);
      }
      const [e, w] = champs, eHome = tb[e] >= tb[w];
      const hi = eHome ? e : w, lo = eHome ? w : e;
      acc.title[series(tru[hi], tru[lo]) ? hi : lo]++;
    }
    return teams.map((t, i) => ({
      team: t.team, conf: t.conf, rating: base[i], proj_w: acc.w[i] / nSims,
      playoff_pct: 100 * acc.playoff[i] / nSims, top6_pct: 100 * acc.top6[i] / nSims,
      playin_pct: 100 * acc.playin[i] / nSims, finals_pct: 100 * acc.finals[i] / nSims,
      title_pct: 100 * acc.title[i] / nSims, avg_seed: acc.seed[i] / nSims}));
  }

  // rating change per team for a list of moves [{key, to}] (mirrors nba.model.trade.trade_delta)
  function playerValue(p, C) {
    const x = p.x == null ? C.repl : p.x;
    return C.slope * (x - C.repl) * (p.mpg || 0) / 48;
  }
  function tradeDelta(byKey, moves, C) {
    const d = {};
    for (const m of moves) {
      const p = byKey[m.key], v = playerValue(p, C);
      d[p.team] = (d[p.team] || 0) - v;
      d[m.to] = (d[m.to] || 0) + v;
    }
    return d;
  }
  // {team: {out, in, ok}} (mirrors nba.model.trade.salary_check)
  function salaryCheck(byKey, moves, C) {
    const r = {};
    for (const m of moves) {
      const p = byKey[m.key], s = p.salary || 0;
      (r[p.team] = r[p.team] || {out: 0, in: 0}).out += s;
      (r[m.to] = r[m.to] || {out: 0, in: 0}).in += s;
    }
    for (const v of Object.values(r)) v.ok = v.in <= v.out || v.in <= C.pct * v.out + C.cushion;
    return r;
  }

  const api = {simulate, tradeDelta, salaryCheck, playerValue, mulberry32};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.SIM = api;
})(typeof self !== "undefined" ? self : this);

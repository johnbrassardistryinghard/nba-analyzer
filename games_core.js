/* Games page core: mirrors src/nba/model/games.py::game_line, absence_adjust, model/strength.py (roster strength,
   absence_change) and src/nba/model/props.py
   (negative binomial). Tested against Python in tests/test_games.py (node). UMD: window.GAMES / module.exports. */
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.GAMES = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  // erf via erfc (Numerical Recipes erfcc, fractional error < 1.2e-7)
  function erf(x) {
    const z = Math.abs(x), t = 1 / (1 + 0.5 * z);
    const r = t * Math.exp(-z * z - 1.26551223 + t * (1.00002368 + t * (0.37409196 + t * (0.09678418 +
      t * (-0.18628806 + t * (0.27886807 + t * (-1.13520398 + t * (1.48851587 + t * (-0.82215223 +
      t * 0.17087277)))))))));
    return x >= 0 ? 1 - r : r - 1;
  }
  function phi(x) { return 0.5 * (1 + erf(x / Math.SQRT2)); }

  // h, a: team inputs {rating, k, ortg, drtg, pace}; lg {ortg, pace}; C {sd, hca, b2b}
  function gameLine(h, a, lg, C, o) {
    o = o || {};
    const pace = lg.pace + h.k * (h.pace - lg.pace) + a.k * (a.pace - lg.pace);
    const offH = lg.ortg + h.k * (h.ortg - lg.ortg) + a.k * (a.drtg - lg.ortg);
    const offA = lg.ortg + a.k * (a.ortg - lg.ortg) + h.k * (h.drtg - lg.ortg);
    let margin = (h.rating + (o.adjH || 0) - a.rating - (o.adjA || 0)) * pace / 100 + (o.neutral ? 0 : C.hca);
    margin += C.b2b * ((o.b2bA ? 1 : 0) - (o.b2bH ? 1 : 0));
    const total = pace * (offH + offA) / 100;
    return { margin: margin, p: phi(margin / C.sd), spread: -margin, total: total,
             ptsH: (total + margin) / 2, ptsA: (total - margin) / 2, pace: pace };
  }

  // A missing player's cost to his team's rating: trade-machine value x share of team games he has played.
  function cost(p, teamGames, C) {
    const x = (p.x === null || p.x === undefined || p.x !== p.x) ? C.repl : p.x;
    const v = C.slope * (x - C.repl) * (p.mpg || 0) / 48;
    const share = teamGames ? Math.min(1, (p.gp || 0) / teamGames) : 0;
    return v * share;
  }

  // Roster strength (model/strength.py::team_strength): 5 x minutes-weighted mean impact.
  // C {unk: impact when unknown, dmin: minutes when unknown}
  function strength(list, C) {
    let sx = 0, sm = 0;
    for (const p of list) {
      const m = (p.mpg === null || p.mpg === undefined || p.mpg !== p.mpg) ? C.dmin : p.mpg;
      const x = (p.x === null || p.x === undefined || p.x !== p.x) ? C.unk : p.x;
      sx += x * m; sm += m;
    }
    return sm > 0 ? 5 * sx / sm : 0;
  }
  // w x (strength without the players in `out` - strength with all): absence_change in model/strength.py
  function strengthAdj(roster, out, C) {
    if (!roster || !roster.length) return 0;
    const left = roster.filter(p => !out.has(p.k));
    if (!left.length) return 0;
    return C.w * (strength(left, C) - strength(roster, C));
  }

  function nbPmf(mu, disp, kmax) {
    mu = Math.max(mu, 1e-9);
    const out = [];
    if (disp <= 1 + 1e-9) {
      out.push(Math.exp(-mu));
      for (let k = 0; k < kmax; k++) out.push(out[k] * mu / (k + 1));
      return out;
    }
    const p = 1 / disp, r = mu / (disp - 1);
    out.push(Math.exp(r * Math.log(p)));
    for (let k = 0; k < kmax; k++) out.push(out[k] * (k + r) / (k + 1) * (1 - p));
    return out;
  }
  function kmax(mu, disp) { return Math.floor(mu + 12 * Math.sqrt(Math.max(disp, 1) * Math.max(mu, 1)) + 10); }
  // P(X > line); a whole-number line pushes on X == line
  function pOver(line, mu, disp) {
    const k = Math.floor(line);
    if (k < 0) return 1;
    const pmf = nbPmf(mu, disp, Math.max(k, 0));
    let c = 0;
    for (let i = 0; i <= k; i++) c += pmf[i];
    return Math.max(0, 1 - c);
  }
  function pPush(line, mu, disp) {
    if (line !== Math.floor(line) || line < 0) return 0;
    return nbPmf(mu, disp, line)[line];
  }
  function quantile(q, mu, disp) {
    const pmf = nbPmf(mu, disp, kmax(mu, disp));
    let c = 0;
    for (let k = 0; k < pmf.length; k++) { c += pmf[k]; if (c >= q) return k; }
    return pmf.length - 1;
  }

  return { erf: erf, phi: phi, gameLine: gameLine, cost: cost, strength: strength, strengthAdj: strengthAdj, nbPmf: nbPmf, pOver: pOver, pPush: pPush,
           quantile: quantile };
});

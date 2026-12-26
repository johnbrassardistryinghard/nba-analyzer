/* Weights Studio scoring core: mirrors nba.model.scale.composite (weighted mean of the available
   0-100 inputs, re-normalised over the weight present, null below the coverage floor). Shared by
   weights.html and tests/test_studio.py (run in node). */
(function (root) {
  function blend(vals, ws, minCov) {
    let num = 0, wsum = 0, total = 0;
    for (let i = 0; i < ws.length; i++) {
      const w = Math.abs(ws[i] || 0), v = vals[i];
      total += w;
      if (v != null && !Number.isNaN(v)) { num += w * v; wsum += w; }
    }
    if (!(total > 0) || wsum / total < Math.max(minCov, 1e-12)) return null;
    return num / wsum;
  }
  // W = {blocks: {offense: w, ...}, metrics: {offense: [w per metric], ...}}
  function score(p, S, W) {
    const bs = S.blocks.map((b, j) => blend(p.x[j], W.metrics[b.key], b.min_cov));
    return {blocks: bs, best: blend(bs, S.blocks.map(b => W.blocks[b.key] || 0), S.best_min_cov)};
  }
  // weights for a preset: its block weights, its metric weights where given, else the defaults
  function presetWeights(S, preset) {
    const W = {blocks: {}, metrics: {}};
    S.blocks.forEach(b => {
      W.blocks[b.key] = preset && preset.blocks && preset.blocks[b.key] != null ? preset.blocks[b.key] : b.weight;
      const pm = preset && preset.metrics && preset.metrics[b.key];
      W.metrics[b.key] = b.metrics.map(m => pm ? (pm[m.m] || 0) : m.w);
    });
    return W;
  }
  // rank among qualified players (1 = best), like nba.model.player._rank_desc
  function rankAll(S, W) {
    const out = S.players.map(p => Object.assign({p}, score(p, S, W)));
    const q = out.filter(r => r.p.q && r.best != null).sort((a, b) => b.best - a.best);
    q.forEach((r, i) => { r.rank = i + 1; });
    return out;
  }
  const api = {blend, score, presetWeights, rankAll};
  root.StudioCore = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof window !== "undefined" ? window : globalThis);

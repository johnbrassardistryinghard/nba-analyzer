/* NBA Season Analyzer: Weights Studio page. Shared helpers come from site.js (NBA.u), which loads first. */
(function () {
  const NBA = window.NBA, {TIER, C, TIER_COLOR, f1, esc, chip, teams, tcolor, shotUrl, ini, avatar, teamCell, sortable, fitCharts, logoOverlay, getMy, setMy, syncMyTeam, axis, plotLayout, title} = NBA.u;

  // ---- Weights Studio: re-rank players live with your own weights (scoring in studio_core.js)
  NBA.studioPage = function () {
    const S = window.STUDIO, C = window.StudioCore, $ = id => document.getElementById(id);
    const pct = (v, tot) => tot > 0 ? Math.round(100 * v / tot) + "%" : "0%";
    const base = C.rankAll(S, C.presetWeights(S, null));
    const baseRank = new Map(base.map(r => [r.p.k, r.rank])), baseBest = new Map(base.map(r => [r.p.k, r.best]));
    let W = C.presetWeights(S, null), active = "default";
    // sliders hold raw weights x100 (0-100); shares are shown normalised
    function panel() {
      $("blocks").innerHTML = S.blocks.map((b, j) => `
        <div class="wblock" data-b="${b.key}">
          <div class="wrow"><span class="wl">${esc(b.label)}</span>
            <input type="range" min="0" max="100" step="0.5" data-b="${b.key}" class="bs" value="${100 * W.blocks[b.key]}">
            <span class="wv" id="bv-${b.key}"></span></div>
          <details><summary>Fine-tune ${esc(b.label.toLowerCase())} stats</summary>
            ${b.metrics.map((m, i) => `<div class="wrow sub"><span class="wl">${esc(m.label)}</span>
              <input type="range" min="0" max="100" step="0.5" data-b="${b.key}" data-i="${i}" class="ms" value="${100 * W.metrics[b.key][i]}">
              <span class="wv" id="mv-${b.key}-${i}"></span></div>`).join("")}
          </details></div>`).join("");
      $("blocks").querySelectorAll("input.bs").forEach(s => s.addEventListener("input", () => {
        W.blocks[s.dataset.b] = +s.value / 100; custom(); }));
      $("blocks").querySelectorAll("input.ms").forEach(s => s.addEventListener("input", () => {
        W.metrics[s.dataset.b][+s.dataset.i] = +s.value / 100; custom(); }));
      labels();
    }
    function labels() {
      const bt = S.blocks.reduce((a, b) => a + W.blocks[b.key], 0);
      S.blocks.forEach(b => {
        $(`bv-${b.key}`).textContent = pct(W.blocks[b.key], bt);
        const mt = W.metrics[b.key].reduce((a, v) => a + v, 0);
        b.metrics.forEach((m, i) => { $(`mv-${b.key}-${i}`).textContent = pct(W.metrics[b.key][i], mt); });
      });
    }
    function presets() {
      $("presets").innerHTML = S.presets.map(p => `<button class="pbtn${p.key === active ? " on" : ""}" data-k="${p.key}">${esc(p.label)}</button>`).join("") +
        (active === "custom" ? `<button class="pbtn on" disabled>Custom</button>` : "");
      $("presets").querySelectorAll("button[data-k]").forEach(b => b.addEventListener("click", () => use(b.dataset.k)));
      const p = S.presets.find(x => x.key === active);
      $("pnote").textContent = p ? p.note : "Your own mix. Copy the share link to send it to someone.";
    }
    function use(key) {
      active = key; W = C.presetWeights(S, S.presets.find(p => p.key === key));
      panel(); presets(); render(); hash();
    }
    function custom() { if (active !== "custom") { active = "custom"; presets(); } labels(); render(); hash(); }
    // share link: #p=<preset> or #w=<blocks>|<metrics per block>, weights x10 as integers
    function hash() {
      const h = active !== "custom" ? "p=" + active :
        "w=" + S.blocks.map(b => Math.round(1000 * W.blocks[b.key])).join(".") + "~" +
        S.blocks.map(b => W.metrics[b.key].map(v => Math.round(1000 * v)).join(".")).join("~");
      history.replaceState(null, "", "#" + h);
    }
    function readHash() {
      const h = decodeURIComponent(location.hash.slice(1));
      if (h.startsWith("p=") && S.presets.some(p => p.key === h.slice(2))) { active = h.slice(2); W = C.presetWeights(S, S.presets.find(p => p.key === active)); return; }
      if (!h.startsWith("w=")) return;
      const parts = h.slice(2).split("~").map(s => s.split(".").map(Number));
      if (parts.length !== S.blocks.length + 1 || parts.some(a => a.some(v => !Number.isFinite(v)))) return;
      S.blocks.forEach((b, j) => {
        if (parts[0][j] != null) W.blocks[b.key] = parts[0][j] / 1000;
        if (parts[j + 1].length === b.metrics.length) W.metrics[b.key] = parts[j + 1].map(v => v / 1000);
      });
      active = "custom";
    }
    const team = [...new Set(S.players.map(p => p.t).filter(Boolean))].sort();
    team.forEach(t => $("team").add(new Option(t, t)));
    function delta(r) {
      const b = baseRank.get(r.p.k);
      if (!r.rank || !b) return `<td class="muted">—</td>`;
      const d = b - r.rank;
      return d === 0 ? `<td class="muted">–</td>` : `<td data-v="${d}"><span class="${d > 0 ? "pos" : "neg"}">${d > 0 ? "▲" : "▼"}${Math.abs(d)}</span></td>`;
    }
    function render() {
      const all = C.rankAll(S, W);
      const q = $("q").value.toLowerCase();
      const rows = all.filter(r => r.best != null && (!$("qual").checked || r.p.q) && (!q || r.p.n.toLowerCase().includes(q)) &&
        (!$("team").value || r.p.t === $("team").value) && (!$("pos").value || r.p.pos === $("pos").value))
        .sort((a, b) => b.best - a.best);
      $("count").textContent = rows.length + " players";
      // biggest movers among the top 60 under either ranking
      const mv = all.filter(r => r.rank && baseRank.get(r.p.k) && (r.rank <= 60 || baseRank.get(r.p.k) <= 60))
        .map(r => ({r, d: baseRank.get(r.p.k) - r.rank})).filter(x => x.d !== 0);
      const up = [...mv].sort((a, b) => b.d - a.d).slice(0, 4), dn = [...mv].sort((a, b) => a.d - b.d).slice(0, 4);
      const chipM = x => `<span class="mchip">${avatar({name: x.r.p.n, team: x.r.p.t, player_id: x.r.p.id})}<b>${esc(x.r.p.n)}</b>` +
        `<span class="${x.d > 0 ? "pos" : "neg"}">${x.d > 0 ? "▲" : "▼"}${Math.abs(x.d)}</span><small>#${x.r.rank}</small></span>`;
      $("movers").innerHTML = mv.length ? `<div><span class="mk">Biggest risers</span>${up.map(chipM).join("")}</div>` +
        `<div><span class="mk">Biggest fallers</span>${dn.map(chipM).join("")}</div>` :
        `<div class="muted">Same order as the default ranking. Pick a preset or move a slider.</div>`;
      $("wtable").tHead.innerHTML = "<tr><th>#</th><th>Δ</th><th class='l'>Player</th><th class='l'>Tm</th><th>Your score</th><th>Default</th>" +
        S.blocks.map(b => `<th>${esc(b.label.slice(0, 3))}</th>`).join("") + "</tr>";
      $("wtable").tBodies[0].innerHTML = rows.slice(0, 300).map(r => `<tr><td class="rkc">${r.rank || "—"}</td>${delta(r)}` +
        `<td class="l"><span class="pl">${avatar({name: r.p.n, team: r.p.t, player_id: r.p.id})}<a href="players/${r.p.k}.html">${esc(r.p.n)}</a></span></td>` +
        `<td class="l">${teamCell(r.p.t)}</td><td>${chip(r.best, f1(r.best))}</td><td class="muted">${f1(baseBest.get(r.p.k))}</td>` +
        r.blocks.map(v => `<td>${v == null ? "—" : chip(v, f1(v))}</td>`).join("") + "</tr>").join("");
    }
    $("reset").addEventListener("click", () => use("default"));
    $("share").addEventListener("click", () => {
      const url = location.href;
      const done = () => { $("copied").textContent = "Link copied: anyone who opens it sees your weights."; };
      if (navigator.clipboard) navigator.clipboard.writeText(url).then(done, () => { $("copied").textContent = url; });
      else $("copied").textContent = url;
    });
    ["q", "team", "pos", "qual"].forEach(id => $(id).addEventListener("input", render));
    readHash(); panel(); presets(); render();
  };
})();

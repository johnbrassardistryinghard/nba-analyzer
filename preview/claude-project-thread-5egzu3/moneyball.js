/* Moneyball page (site/money_page.py): player whiteboard, replace a star, team evaluation.
   MB.init(players, meta) once, then MB.board(), MB.replace(stars), MB.team(teams). */
window.MB = {};
(function () {
const $ = id => document.getElementById(id);
const usd = v => v == null ? "—" : (v < 0 ? "−" : "") + "$" + (Math.abs(v) / 1e6).toFixed(1) + "M";
const sg = (v, d = 2) => v == null ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(d);
const cls = v => v > 0 ? "pos" : v < 0 ? "neg" : "";
const opt = (sel, value, text) => { const o = document.createElement("option"); o.value = value;
  o.textContent = text; sel.appendChild(o); };
const go = (id) => { const el = $(id); if (el) el.scrollIntoView({behavior: "smooth", block: "start"}); };
let P = [], F = {}, byId = {}, stars = {};

MB.init = function (players, meta) { P = players; F = meta; P.forEach(p => { byId[p.id] = p; }); };
// What helps (+) or hurts (−) a player, in words that read right either way ("+ Few turnovers").
const PIECE = {scoring: ["Efficient scoring", "Inefficient scoring"], volume: ["Shot volume", "Low shot volume"],
  ast36: ["Passing", "Few assists"], tov36: ["Few turnovers", "Turnovers"], orb36: ["Offensive boards", "Few offensive boards"],
  fg3a36: ["3-point volume", "Few threes"], defense: ["Defense", "Defense"]};
MB.piece = (c, good) => c == null ? "" : (PIECE[c] || [F.labels[c], F.labels[c]])[good ? 0 : 1];

/* ---- Player board: the formula worked out for one player ---- */
function card(p) {
  let rows = "";
  F.feats.forEach(c => {
    const avg = c === "scoring" ? 0 : F.league[c];
    rows += `<tr><td class="l">${F.labels[c]}</td><td>${c === "scoring" ? sg(p.x[c], 1) : (p.x[c] ?? 0).toFixed(1)}</td>` +
      `<td>${avg.toFixed(1)}</td><td>× ${sg(F.w[c])}</td><td class="${cls(p.c[c])}">${sg(p.c[c])}</td>` +
      `<td class="${cls(p.w[c])}">${sg(p.w[c], 1)}</td></tr>`;
  });
  rows += `<tr><td class="l">Being on the floor (average player vs bench)</td><td></td><td></td><td></td>` +
    `<td>${sg(p.base - F.repl)}</td><td>${sg(p.w.minutes, 1)}</td></tr>`;
  rows += `<tr><td class="l">Defense (on-court results)</td><td></td><td></td><td></td>` +
    `<td class="${cls(p.def)}">${sg(p.def)}</td><td class="${cls(p.w.defense)}">${sg(p.w.defense, 1)}</td></tr>`;
  const verdict = p.sur == null ? "No salary on file." : p.sur > 0 ?
    `A bargain: worth ${usd(p.sur)} more than his salary.` : `Paid ${usd(-p.sur)} more than the formula says he is worth.`;
  const rep = stars[p.id] != null ? `<p class="mbjump"><a href="#" data-rep="${stars[p.id]}">Find cheaper players who add as many wins →</a></p>` : "";
  return `<div class="cards two-up" style="margin-bottom:14px">` +
    `<div class="card"><div class="k">Rating</div><div class="v">${sg(p.rt)}</div><div class="s">points per 100 possessions vs an average player (offense ${sg(p.off)}, defense ${sg(p.def)})</div></div>` +
    `<div class="card"><div class="k">Wins added</div><div class="v">${sg(p.wins, 1)}</div><div class="s">over a bench player, full-season pace, ${p.mpg ?? "—"} minutes a game</div></div>` +
    `<div class="card"><div class="k">Worth vs salary</div><div class="v">${usd(p.worth)}</div><div class="s">paid ${usd(p.sal)}. ${verdict}</div></div></div>` + rep +
    `<div class="tablewrap"><table class="data"><thead><tr><th>Stat</th><th>His per 36</th><th>League avg</th><th>Weight</th><th>Points per 100</th><th>Wins</th></tr></thead>` +
    `<tbody>${rows}<tr><td class="l"><b>Total</b></td><td></td><td></td><td></td><td><b>${sg(p.rt - F.repl)}</b></td><td><b>${sg(p.wins, 1)}</b></td></tr></tbody></table></div>` +
    `<p class="caption">Wins × ${usd(F.rate)} per win + the ${usd(F.minsal)} minimum salary = worth ${usd(p.worth)}. ` +
    `Points per 100 here are counted above a bench player (replacement level ${sg(F.repl)}).${p.k ? ` <a href="players/${p.k}.html">Player page</a>.` : ""}</p>`;
}
MB.showPlayer = function (id) {
  const sel = $("mbp"); if (!sel || !byId[id]) return;
  if (![...sel.options].some(o => o.value === String(id))) opt(sel, id, byId[id].n + " (" + byId[id].t + ")");
  sel.value = String(id); sel.dispatchEvent(new Event("change")); go("mb-board");
};
MB.board = function () {
  const sel = $("mbp");
  P.filter(p => p.q).sort((a, b) => (b.wins ?? -99) - (a.wins ?? -99)).forEach(p => opt(sel, p.id, p.n + " (" + p.t + ")"));
  const draw = () => { const p = byId[sel.value]; $("mbcard").innerHTML = p ? card(p) : ""; };
  sel.addEventListener("change", draw);
  $("mbcard").addEventListener("click", e => { const a = e.target.closest("a[data-rep]"); if (!a) return;
    e.preventDefault(); MB.showStar(+a.dataset.rep); });
  const want = new URLSearchParams(location.hash.slice(1)).get("p"); if (want && byId[want]) sel.value = want;
  draw();
};

/* ---- Replace a star cheaply ---- */
let S = [];
MB.showStar = function (i) { const sel = $("mbs"); if (!sel) return; sel.value = String(i);
  sel.dispatchEvent(new Event("change")); go("mb-replace"); };
MB.replace = function (list) {
  S = list; const sel = $("mbs");
  S.forEach((s, i) => { stars[s.id] = i; opt(sel, i, s.n + " (" + s.t + "), " + usd(s.sal)); });
  const draw = () => {
    const s = S[+sel.value]; if (!s) return;
    let h = `<p class="mbline"><b>${s.n}</b> (${s.t}${s.pos ? ", " + s.pos : ""}) adds <b>${sg(s.wins, 1)}</b> wins at full-season pace and is paid <b>${usd(s.sal)}</b>.</p>`;
    if (!s.combos.length) h += `<p>No one or two players on other teams${s.pos ? " at the same position" : ""} add as many wins for less money.</p>`;
    else h += `<div class="mbreps">` + s.combos.map((c, k) =>
      `<div class="card mbrep"><div class="k">Option ${k + 1}</div><div class="v">${c.names.map((n, i) =>
        `<a href="#" data-pid="${c.ids[i]}">${n}</a> <span class="muted">${c.teams[i]}${c.pos && c.pos[i] ? " " + c.pos[i] : ""}</span>`).join(" + ")}</div>` +
      `<div class="s">${sg(c.wins, 1)} wins for ${usd(c.salary)}, saving <b class="pos">${usd(s.sal - c.salary)}</b></div></div>`).join("") + `</div>`;
    $("mbrep").innerHTML = h;
  };
  sel.addEventListener("change", draw);
  $("mbrep").addEventListener("click", e => { const a = e.target.closest("a[data-pid]"); if (!a) return;
    e.preventDefault(); MB.showPlayer(+a.dataset.pid); });
  const want = new URLSearchParams(location.hash.slice(1)).get("s");
  if (want != null) { const i = S.findIndex(s => String(s.id) === want); if (i >= 0) sel.value = String(i); }
  draw();
  const b = $("mbp"); if (b) b.dispatchEvent(new Event("change"));  // board card gains its "find cheaper" link
};

/* ---- Team evaluation: who adds wins and who costs them ---- */
MB.team = function (T) {
  const sel = $("mbt");
  Object.keys(T).sort((a, b) => T[a].name.localeCompare(T[b].name)).forEach(t => opt(sel, t, T[t].name));
  const draw = () => {
    const t = sel.value, info = T[t];
    const ps = P.filter(p => p.t === t && p.wins != null).sort((a, b) => b.wins - a.wins);
    const tot = ps.reduce((a, p) => a + p.wins, 0), plus = ps.filter(p => p.wins > 0), minus = ps.filter(p => p.wins < 0);
    const top = Math.max(0.5, ...ps.map(p => Math.abs(p.wins)));
    const head = `<div class="cards" style="margin-bottom:14px">` +
      `<div class="card"><div class="k">Record</div><div class="v">${info.w}-${info.l}</div><div class="s">${info.actual.toFixed(1)} wins at full-season pace</div></div>` +
      `<div class="card"><div class="k">Formula says</div><div class="v">${info.pred.toFixed(1)}</div><div class="s">wins at full-season pace from its players' ratings</div></div>` +
      `<div class="card"><div class="k">Adding wins</div><div class="v pos">${plus.length}</div><div class="s">players, ${sg(plus.reduce((a, p) => a + p.wins, 0), 1)} wins together</div></div>` +
      `<div class="card"><div class="k">Costing wins</div><div class="v neg">${minus.length}</div><div class="s">players, ${sg(minus.reduce((a, p) => a + p.wins, 0), 1)} wins together</div></div></div>`;
    const rows = ps.map(p => {
      const pct = Math.abs(p.wins) / top * 50, small = p.min < F.small;
      const why = [p.bp ? `<span class="pos">+ ${MB.piece(p.bp, true)}</span>` : "", p.wp ? `<span class="neg">− ${MB.piece(p.wp, false)}</span>` : ""]
        .filter(Boolean).join(" · ");
      return `<div class="mbt-row${small ? " small" : ""}"><div class="mbt-name"><a href="#" data-pid="${p.id}">${p.n}</a>` +
        `<div class="muted">${p.mpg ?? "—"} mpg${small ? ", few minutes" : ""}${why ? " · " + why : ""}</div></div>` +
        `<div class="mbt-bar"><i class="${p.wins >= 0 ? "up" : "down"}" style="${p.wins >= 0 ? "left:50%" : "right:50%"};width:${pct.toFixed(1)}%"></i></div>` +
        `<b class="mbt-val ${cls(p.wins)}">${sg(p.wins, 1)}</b></div>`;
    }).join("");
    const tbl = `<div class="tablewrap" style="margin-top:14px"><table class="data"><thead><tr><th>Player</th><th>Min/g</th>` +
      `<th>Offense</th><th>Defense</th><th>Wins</th><th>Salary</th><th>Worth − salary</th></tr></thead><tbody>` +
      ps.map(p => `<tr><td class="l">${p.n}</td><td>${p.mpg ?? "—"}</td><td class="${cls(p.off)}">${sg(p.off, 1)}</td>` +
        `<td class="${cls(p.def)}">${sg(p.def, 1)}</td><td class="${cls(p.wins)}"><b>${sg(p.wins, 1)}</b></td>` +
        `<td>${usd(p.sal)}</td><td class="${cls(p.sur)}">${p.sur == null ? "—" : usd(p.sur)}</td></tr>`).join("") +
      `</tbody></table></div>`;
    $("mbteam").innerHTML = head + `<div class="mbt-list">${rows}</div>` +
      `<p class="caption">${ps.length} players, ${sg(tot, 1)} wins over bench players in all. Tap a name for the full formula.</p>` + tbl;
  };
  sel.addEventListener("change", draw);
  $("mbteam").addEventListener("click", e => { const a = e.target.closest("a[data-pid]"); if (!a) return;
    e.preventDefault(); MB.showPlayer(+a.dataset.pid); });
  const want = new URLSearchParams(location.hash.slice(1)).get("t");
  sel.value = want && T[want] ? want : sel.options[0].value;
  draw();
};
})();

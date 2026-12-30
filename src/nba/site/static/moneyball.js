/* Moneyball page (site/money_page.py): what a player is worth, replace a star, team evaluation, team cap sheets.
   Reads window.MONEY (data/money.js); MB.start() runs once, after site.js. Links: money.html#p=<player id>,
   #s=<player id> (replace him), #t=<team> (evaluation), #c=<team> (cap sheet); each opens its own tab.
   Colors: worth = blue, market price = orange, salary = grey, on every chart and bar. */
window.MB = {};
(function () {
const $ = id => document.getElementById(id);
const usd = v => v == null ? "—" : (v < 0 ? "−" : "") + "$" + (Math.abs(v) / 1e6).toFixed(1) + "M";
const usds = v => v == null ? "—" : (Math.abs(v) < 5e4 ? "" : v > 0 ? "+" : "−") + "$" + (Math.abs(v) / 1e6).toFixed(1) + "M";
const zero = (v, d) => Math.abs(v) < 0.5 * 10 ** -d;   // rounds to zero: no sign, no color
const sg = (v, d = 2) => v == null ? "—" : (zero(v, d) ? "" : v > 0 ? "+" : "−") + Math.abs(v).toFixed(d);
const cls = (v, d = 1) => v == null || zero(v, d) ? "" : v > 0 ? "pos" : "neg";
const pct = v => v >= 99.5 && v < 100 ? ">99%" : v > 0 && v < 1 ? "<1%" : v.toFixed(0) + "%";
const season = h => { const y = F.season + h; return (y - 1) + "-" + String(y).slice(2); };
const opt = (sel, value, text) => { const o = document.createElement("option"); o.value = value;
  o.textContent = text; sel.appendChild(o); };
let P = [], F = {}, byId = {}, S = [], T = {}, CAP = {}, starAt = {};

/* ---- tabs and links ---- */
const HOME = {p: ["players", "mb-board", "mbp"], s: ["tools", "mb-replace", "mbs"], t: ["tools", "mb-team", "mbt"],
  c: ["tools", "mb-cap", "mbc"]};
const ANCHOR = {"mb-board": "players", "mb-replace": "tools", "mb-team": "tools", "mb-cap": "tools",
  "mb-list": "story", "mb-hero": "story"};
function openTab(name) {
  const b = document.querySelector(`.tabs button[data-name="${name}"]`);
  if (b && !b.classList.contains("on")) b.click();
}
function show(kind, value, smooth) {
  const [tab, spot, box] = HOME[kind], sel = $(box);
  if (!sel) return;
  if (kind === "p" && byId[value] && ![...sel.options].some(o => o.value === String(value)))
    opt(sel, value, byId[value].n + " (" + byId[value].t + ")");
  if (![...sel.options].some(o => o.value === String(value))) return;
  openTab(tab);
  sel.value = String(value); sel.dispatchEvent(new Event("change"));
  $(spot).scrollIntoView({behavior: smooth ? "smooth" : "auto", block: "start"});
}
MB.route = function () {
  const h = location.hash.slice(1), q = new URLSearchParams(h);
  for (const kind of Object.keys(HOME)) if (q.get(kind)) return show(kind, q.get(kind));
  if (ANCHOR[h]) { openTab(ANCHOR[h]); history.replaceState(null, "", "#" + h);
    const el = $(h); if (el) el.scrollIntoView({block: "start"}); }
};
/* a picked value becomes the page's link, so it can be shared */
const link = (kind, sel) => sel.addEventListener("change", () => history.replaceState(null, "", `#${kind}=${sel.value}`));
const jumps = (id) => $(id).addEventListener("click", e => { const a = e.target.closest("a[data-pid],a[data-star]");
  if (!a) return; e.preventDefault(); a.dataset.pid ? show("p", a.dataset.pid, true) : show("s", a.dataset.star, true); });

/* What helps (+) or hurts (−) a player, in words that read right either way ("+ Few turnovers"). */
const PIECE = {scoring: ["Efficient scoring", "Inefficient scoring"], volume: ["Shot volume", "Low shot volume"],
  ast36: ["Passing", "Few assists"], tov36: ["Few turnovers", "Turnovers"], orb36: ["Offensive boards", "Few offensive boards"],
  fg3a36: ["3-point volume", "Few threes"], defense: ["Defense", "Defense"],
  rest: ["Impact beyond the box score", "Less impact than his box score"]};
MB.piece = (c, good) => c == null ? "" : (PIECE[c] || [c, c])[good ? 0 : 1];

/* ---- one player: paid, market price, worth; the contract; his team; and why ---- */
function bars(p) {
  const top = Math.max(p.sal || 0, p.mkt || 0, p.worth || 0) || 1;
  const row = (k, name, v, note) => v == null ? "" : `<div class="mbv"><div class="mbv-k"><b>${name}</b><span>${note}</span></div>` +
    `<div class="mbv-t"><i class="${k}" style="width:${Math.max(0.5, v / top * 100).toFixed(1)}%"></i></div><div class="mbv-v">${usd(v)}</div></div>`;
  return `<div class="mbvs">` + row("paid", "Paid", p.sal, "his salary this season") +
    row("market", "Market price", p.mkt, "what teams pay for his numbers at his age") +
    row("worth", "Worth", p.worth, "what his play adds, in dollars") + `</div>`;
}
function verdict(p) {
  if (p.sal == null) return "No salary on file (a two-way or 10-day deal).";
  let s = p.sur > 0 ? `This season he is worth <b class="pos">${usd(p.sur)}</b> more than he is paid.`
    : `This season he is paid <b class="neg">${usd(-p.sur)}</b> more than he is worth.`;
  if (p.dead) s += ` ${p.dead[0]} still pays him another ${usd(p.dead[1])} from a deal it waived.`;
  if (p.both) s += " Two teams pay him; the split was not available, so this is what they pay together.";
  return s;
}
function tiles(p) {
  const t = [];
  if (p.tot) {
    const n = p.s.length, last = p.s[n - 1], range = p.tot[2] - p.tot[1] > 5e5 ? ` Likely between ${usds(p.tot[1])} and ${usds(p.tot[2])}.` : "";
    let o = "";
    if (n > 1 && last[3]) {   // an option for next season is decided on the projection alone: all or nothing
      const his = last[3] === "player", k = last[4], [stay, go] = his ? ["him to stay", "him to leave"] : ["it to keep him", "it to let him go"];
      o = ` The last season is ${his ? "his" : "the team's"} choice; ` + (k > .9 ? `we expect ${stay}.` : k < .1 ? `we expect ${go}.` :
        `${his ? "he stays" : "it keeps him"} in ${pct(100 * k)} of our simulations.`);
    }
    t.push([`Contract value`, `<span class="${cls(p.tot[0])}">${usds(p.tot[0])}</span>`,
      (n > 1 ? `worth minus salary over ${n} seasons.` : `worth minus salary over the rest of this season, his last under contract.`) + range + o]);
  }
  else if (p.sal != null && F.projects) t.push(["Contract value", "—", "He has played too few minutes this season to project his next ones."]);
  t.push(["Wins added", sg(p.wins, 1), `over a bench player at a full-season pace, ${p.mpg ?? "—"} minutes a game.` +
    (p.next == null ? "" : ` Next season we expect ${sg(p.next, 1)}.`)]);
  if (p.lost) t.push(["To his team", `${p.lost[0].toFixed(1)} wins`, `Without him the rest of the season, ${p.t}'s title odds go from ` +
    `${pct(p.lost[3])} to ${pct(p.lost[4])} and its playoff odds from ${pct(p.lost[1])} to ${pct(p.lost[2])}.`]);
  return `<div class="cards mbtiles">` + t.map(([k, v, s]) =>
    `<div class="card"><div class="k">${k}</div><div class="v">${v}</div><div class="s">${s}</div></div>`).join("") + `</div>`;
}
function why(p) {
  if (!p.w || !F.w) return "";
  const n = F.feats.length, L = F.labels, k = v => v == null ? "—" : usds(v * F.rate);
  const row = (name, his, avg, w, pts, wins, muted) => `<tr><td class="l">${name}</td><td>${his}</td><td class="big">${avg}</td><td class="big">${w}</td>` +
    `<td class="${muted ? "" : cls(pts, 2)}">${sg(pts)}</td><td class="${muted ? "" : cls(wins)}">${sg(wins, 1)}</td><td class="${muted ? "" : cls(wins)}">${k(wins)}</td></tr>`;
  let rows = row("Being on the floor (average player vs bench)", "", "", "", p.base - F.repl, p.w[n + 2], true);
  F.feats.forEach((c, i) => { rows += row(L[c], c === "scoring" ? sg(p.x[i], 1) : (p.x[i] ?? 0).toFixed(1),
    F.league[i].toFixed(1), "× " + sg(F.w[i]), p.c[i], p.w[i]); });
  rows += row(L.defense, "", "", "", p.def, p.w[n]) + row(L.rest, "", "", "", p.rest, p.w[n + 1]);
  return `<h3 class="sub">Why: his wins, stat by stat</h3><div class="tablewrap"><table class="data mbwhy"><thead><tr><th class="l">Stat</th>` +
    `<th>His per 36</th><th class="big">League avg</th><th class="big">Weight</th><th>Points per 100</th><th>Wins</th><th>Dollars</th></tr></thead><tbody>${rows}` +
    `<tr><td class="l"><b>Total</b></td><td></td><td class="big"></td><td class="big"></td><td><b>${sg(p.rt - F.repl)}</b></td><td><b>${sg(p.wins, 1)}</b></td><td><b>${k(p.wins)}</b></td></tr>` +
    `</tbody></table></div><p class="cap">${p.wins > 0 ? `${usd(p.wins * F.rate)} for his wins + the ${usd(F.minsal)} minimum salary = worth ${usd(p.worth)}.` :
      `He adds no wins over a bench player so far, so he is worth the ${usd(F.minsal)} minimum salary.`} ` +
    `"${L.rest}" is the rest of his impact rating (${sg(p.rt, 1)}): lineup results and other measures these stats do not see.</p>`;
}
function seasonChart(p) {
  const el = $("mbchart"); if (!el || !window.Plotly || !p.s || p.s.length < 2) return;
  const {C, plotLayout, axis} = NBA.u;
  const narrow = el.clientWidth < 480;
  const x = p.s.map((s, h) => (narrow ? season(h).slice(2) : season(h)) + (s[3] ? `<br>${narrow ? "" : s[3] + " "}option` : ""));
  const bar = (name, i, color) => ({type: "bar", name, x, y: p.s.map(s => s[i] / 1e6), marker: {color},
    customdata: p.s.map(s => [s[5], usd(s[2])]), hovertemplate: i === 0 ?
      "%{x}<br>Worth $%{y:.1f}M (%{customdata[0]:.1f} wins)<extra></extra>" :
      "%{x}<br>Salary $%{y:.1f}M in today's money (%{customdata[1]} on paper)<extra></extra>"});
  Plotly.newPlot(el, [bar("Worth", 0, C.cat[0]), bar("Salary", 1, "#5d6b86")], plotLayout({barmode: "group", bargap: .35, bargroupgap: .08,
    height: 270, margin: {l: 52, r: 8, t: 34, b: 44}, legend: {orientation: "h", y: 1.18, x: 0, font: {color: C.text2}},
    xaxis: axis({type: "category", showgrid: false, tickangle: 0}), yaxis: axis({tickprefix: "$", ticksuffix: "M", rangemode: "tozero"})}),
    {displaylogo: false, responsive: true, displayModeBar: false});
}
function card(p) {
  const more = [p.k ? `<a href="players/${p.k}.html">${p.n}'s page</a>` : "",
    starAt[p.id] != null ? `<a href="#" data-star="${p.id}">Find cheaper players who add as many wins</a>` : ""].filter(Boolean).join(" · ");
  const chart = p.s && p.s.length > 1;
  return `<div class="mbtop${chart ? "" : " one"}"><div>${bars(p)}<p class="mbline">${verdict(p)}</p><p class="mbjump">${more}</p></div>` +
    (chart ? `<div><h3 class="sub">Worth against salary, season by season</h3><div id="mbchart"></div></div>` : "") + `</div>` + tiles(p) + why(p) +
    (F.contracts_day ? `<p class="cap">Contracts as of ${F.contracts_day}.</p>` : "");
}
function board() {
  const sel = $("mbp"); if (!sel) return;
  P.filter(p => p.q).sort((a, b) => (b.wins ?? -99) - (a.wins ?? -99)).forEach(p => opt(sel, p.id, p.n + " (" + p.t + ")"));
  sel.addEventListener("change", () => { const p = byId[sel.value]; $("mbcard").innerHTML = p ? card(p) : ""; if (p) seasonChart(p); });
  jumps("mbcard"); sel.dispatchEvent(new Event("change")); link("p", sel);
}

/* ---- replace a star cheaply ---- */
function replace() {
  const sel = $("mbs"); if (!sel) return;
  S = S.filter(s => byId[s.id]);
  S.forEach(s => { const p = byId[s.id]; starAt[s.id] = s; opt(sel, s.id, p.n + " (" + p.t + "), " + usd(p.sal)); });
  sel.addEventListener("change", () => {
    const s = starAt[sel.value]; if (!s) return;
    const p = byId[s.id];
    let h = `<p class="mbline"><b>${p.n}</b> (${p.t}) adds <b>${sg(p.wins, 1)}</b> wins at a full-season pace and is paid <b>${usd(p.sal)}</b>.</p>`;
    if (!s.combos.length) h += "<p>No one or two players on other teams add as many wins for less money.</p>";
    else h += `<div class="mbreps">` + s.combos.map((c, k) =>
      `<div class="card mbrep"><div class="k">Option ${k + 1}</div><div class="v"><span>${c.names.map((n, i) =>
        `<a href="#" data-pid="${c.ids[i]}">${n}</a> <span class="muted">${c.teams[i]}</span>`).join(" + ")}</span></div>` +
      `<div class="s">${sg(c.wins, 1)} wins for ${usd(c.salary)}, saving <b class="pos">${usd(p.sal - c.salary)}</b></div></div>`).join("") + `</div>`;
    $("mbrep").innerHTML = h;
  });
  jumps("mbrep"); sel.dispatchEvent(new Event("change")); link("s", sel);
}

/* ---- team evaluation: who adds wins and who costs them ---- */
function team() {
  const sel = $("mbt"); if (!sel) return;
  Object.keys(T).sort((a, b) => T[a].name.localeCompare(T[b].name)).forEach(t => opt(sel, t, T[t].name));
  sel.addEventListener("change", () => {
    const t = sel.value, info = T[t]; if (!info) return;
    const ps = P.filter(p => p.t === t && p.wins != null).sort((a, b) => b.wins - a.wins);
    const sum = q => q.reduce((a, p) => a + p.wins, 0), plus = ps.filter(p => p.wins > 0), minus = ps.filter(p => p.wins < 0);
    const top = Math.max(0.5, ...ps.map(p => Math.abs(p.wins)));
    const c = (k, v, s, x = "") => `<div class="card"><div class="k">${k}</div><div class="v ${x}">${v}</div><div class="s">${s}</div></div>`;
    const head = `<div class="cards" style="margin-bottom:14px">` +
      c("Record", `${info.w}-${info.l}`, `${info.actual.toFixed(1)} wins at a full-season pace`) +
      c("Players say", info.pred.toFixed(1), "wins at a full-season pace, from its players' ratings") +
      c("Adding wins", plus.length, `players, ${sg(sum(plus), 1)} wins together`, "pos") +
      c("Costing wins", minus.length, `players, ${sg(sum(minus), 1)} wins together`, "neg") + `</div>`;
    const rows = ps.map(p => {
      const w = Math.abs(p.wins) / top * 50, small = p.min < F.small;
      const words = [p.bp ? `<span class="pos">+ ${MB.piece(p.bp, true)}</span>` : "", p.wp ? `<span class="neg">− ${MB.piece(p.wp, false)}</span>` : ""]
        .filter(Boolean).join(" · ");
      return `<div class="mbt-row${small ? " small" : ""}"><div class="mbt-name"><a href="#" data-pid="${p.id}">${p.n}</a>` +
        `<div class="muted">${p.mpg ?? "—"} mpg${small ? ", few minutes" : ""}${words ? " · " + words : ""}</div></div>` +
        `<div class="mbt-bar"><i class="${p.wins >= 0 ? "up" : "down"}" style="${p.wins >= 0 ? "left:50%" : "right:50%"};width:${w.toFixed(1)}%"></i></div>` +
        `<b class="mbt-val ${cls(p.wins)}">${sg(p.wins, 1)}</b></div>`;
    }).join("");
    const tbl = `<div class="tablewrap" style="margin-top:14px"><table class="data"><thead><tr><th class="l">Player</th><th>Min/g</th>` +
      `<th>Impact rating</th><th>Wins</th><th>Paid</th><th>Worth</th><th>Worth − paid</th><th>Contract value</th></tr></thead><tbody>` +
      ps.map(p => `<tr><td class="l">${p.n}</td><td>${p.mpg ?? "—"}</td><td class="${cls(p.rt)}">${sg(p.rt, 1)}</td>` +
        `<td class="${cls(p.wins)}"><b>${sg(p.wins, 1)}</b></td><td>${usd(p.sal)}</td><td>${usd(p.worth)}</td>` +
        `<td class="${cls(p.sur)}">${usds(p.sur)}</td><td class="${p.tot ? cls(p.tot[0]) : ""}">${p.tot ? usds(p.tot[0]) : "—"}</td></tr>`).join("") +
      `</tbody></table></div>`;
    $("mbteam").innerHTML = head + `<div class="mbt-list">${rows}</div>` +
      `<p class="cap">${ps.length} players, ${sg(sum(ps), 1)} wins over bench players in all. Tap a name for his full numbers.</p>` + tbl;
  });
  jumps("mbteam"); sel.dispatchEvent(new Event("change")); link("t", sel);
}

/* ---- team cap sheets: the server draws the lines, this swaps the team's bars ---- */
function cap() {
  const sel = $("mbc"); if (!sel) return;
  const name = t => T[t] ? T[t].name : t;
  Object.keys(CAP).sort((a, b) => a.localeCompare(b)).forEach(t => opt(sel, t, name(t)));
  sel.addEventListener("change", () => {
    const gd = document.querySelector("#mbcap .js-plotly-plot"), r = CAP[sel.value];
    if (gd && r) Plotly.restyle(gd, {y: [r.firm, r.opt], customdata: [r.n, r.n]}, [0, 1]);
  });
  link("c", sel);
}

MB.start = function () {
  const D = window.MONEY; if (!D) return;
  P = D.players; F = D.meta; S = D.stars; T = D.teams; CAP = D.cap;
  P.forEach(p => { byId[p.id] = p; });
  replace(); board(); team(); cap();
  MB.route(); window.addEventListener("hashchange", MB.route);
};
})();

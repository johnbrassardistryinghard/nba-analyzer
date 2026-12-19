/* NBA Season Analyzer — client-side behaviour (no framework). Broadcast theme. */
(function () {
  const TIER = {"MVP Tier": "t1", "All-NBA": "t2", "All-Star": "t3", "Starter": "t4", "Quality Starter": "t5",
                "Rotation": "t6", "Bench/Developing": "t7"};
  // chart tokens (match theme.py): dataviz dark categorical order, one-hue blue sequential
  const C = {text: "#eef2f8", text2: "#b9c3d6", muted: "#7f8ca6", grid: "#1c2741", axis: "#28365a", panel: "#0f182b",
             cat: ["#3987e5", "#d95926", "#199e70", "#c98500", "#d55181", "#0ca30c", "#9085e9", "#e66767"]};
  const TIER_COLOR = {"MVP Tier": "#f5b324", "All-NBA": "#dfe6f2", "All-Star": "#3987e5", "Starter": "#2a6fc4",
                      "Quality Starter": "#5c6f93", "Rotation": "#3d4a66", "Bench/Developing": "#2b3650"};
  const f1 = v => v == null ? "—" : (+v).toFixed(1);
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  const chip = (v, text) => {
    if (v == null) return text;
    if (v >= 90) return `<span class="sc top">${text}</span>`;
    const a = Math.max(0, Math.min(1, (v - 35) / 55)) * 0.55;
    return `<span class="sc" style="--a:${a.toFixed(2)}">${text}</span>`;
  };
  const teams = () => (window.META && window.META.teams) || {};
  const tcolor = t => (teams()[t] || ["#5b6b86"])[0];
  const shotUrl = (pid, size) => pid ? `https://cdn.nba.com/headshots/nba/latest/${size || "260x190"}/${pid}.png` : "";
  const ini = n => String(n || "").replace(/\./g, "").split(/\s+/).filter(w => /^[A-Za-z]/.test(w)).slice(0, 2).map(w => w[0]).join("").toUpperCase();
  const avatar = (p, cls) => `<span class="av ${cls ?? "sm"}" style="--tc:${tcolor(p.team)}"><span class="ini">${esc(ini(p.name))}</span>` +
    (p.player_id ? `<img src="${shotUrl(p.player_id)}" alt="" loading="lazy" onerror="this.remove()">` : "") + "</span>";
  const teamCell = t => { if (!t) return ""; const lg = (teams()[t] || [])[1];
    return `<span class="tm">${lg ? `<img src="${lg}" alt="" loading="lazy" onerror="this.remove()">` : `<i class="tdot" style="--tc:${tcolor(t)}"></i>`}${esc(t)}</span>`; };

  // ---- nav: when the links overflow, fade the right edge (more to scroll) and keep the current page in view
  const nav = document.querySelector("header nav") || document.querySelector("nav");
  if (nav) {
    const on = nav.querySelector("a.on");
    if (on) {  // positions relative to the nav's visible box (offsetLeft would count the logo too)
      const nr = nav.getBoundingClientRect(), r = on.getBoundingClientRect();
      if (r.right > nr.right) nav.scrollLeft += r.left - nr.left - 24;
    }
    const fade = () => nav.classList.toggle("more", nav.scrollLeft + nav.clientWidth < nav.scrollWidth - 4);
    nav.addEventListener("scroll", fade, {passive: true}); window.addEventListener("resize", fade); fade();
  }

  // ---- generic: sortable server-rendered tables + row filters
  function sortable(table) {
    table.querySelectorAll("th").forEach((th, idx) => th.addEventListener("click", () => {
      const asc = !th.classList.contains("asc");
      table.querySelectorAll("th").forEach(h => h.classList.remove("asc", "desc"));
      th.classList.add(asc ? "asc" : "desc");
      const rows = [...table.tBodies[0].rows];
      const key = r => { const c = r.cells[idx]; return c.dataset.v !== undefined ? +c.dataset.v : c.textContent.trim().toLowerCase(); };
      rows.sort((a, b) => { const x = key(a), y = key(b); return (x > y ? 1 : x < y ? -1 : 0) * (asc ? 1 : -1); });
      rows.forEach(r => table.tBodies[0].appendChild(r));
    }));
  }
  document.querySelectorAll("table.sortable").forEach(sortable);
  document.querySelectorAll("select.rowfilter").forEach(sel => sel.addEventListener("change", () => {
    const t = sel.closest("section").querySelector("table");
    [...t.tBodies[0].rows].forEach(r => { r.hidden = sel.value && r.dataset.filter !== sel.value; });
  }));

  // Plotly sizes a chart when its markup is parsed, before later grid columns exist; re-fit every chart
  // to its final container once the page has laid out, and whenever a container changes size.
  const fitCharts = () => window.Plotly && document.querySelectorAll(".js-plotly-plot").forEach(el => Plotly.Plots.resize(el));
  window.addEventListener("load", fitCharts);

  // Team logos as quadrant markers: plain <img> overlays positioned on trace 0's points (see quadrant.py).
  function logoOverlay(gd) {
    const L = gd.layout && gd.layout.meta && gd.layout.meta.logos, fl = gd._fullLayout, tr = gd._fullData && gd._fullData[0];
    if (!L || !fl || !tr || !fl.xaxis) return;
    let ov = gd.querySelector(":scope > .logo-ov");
    if (!ov) {
      ov = document.createElement("div"); ov.className = "logo-ov";
      ov.innerHTML = L.map(u => `<img src="${u}" alt="" onerror="this.remove()">`).join("");
      gd.appendChild(ov);
    }
    const xa = fl.xaxis, ya = fl.yaxis, imgs = ov.querySelectorAll("img");
    imgs.forEach((img, i) => {
      const x = tr.x[i], y = tr.y[i];
      if (x == null || y == null) { img.style.display = "none"; return; }
      img.style.left = (xa._offset + xa.l2p(x)) + "px"; img.style.top = (ya._offset + ya.l2p(y)) + "px";
    });
  }
  window.addEventListener("load", () => document.querySelectorAll(".js-plotly-plot").forEach(gd => {
    logoOverlay(gd);
    if (gd.on) gd.on("plotly_afterplot", () => logoOverlay(gd));
  }));
  if (window.ResizeObserver) {
    const ro = new ResizeObserver(entries => entries.forEach(e => window.Plotly && Plotly.Plots.resize(e.target)));
    window.addEventListener("load", () => document.querySelectorAll(".js-plotly-plot").forEach(el => ro.observe(el.parentElement)));
  }

  // simple tabs: <div class="tabs"><button data-tab="0">…</button>…</div> followed by .tabpane siblings
  document.querySelectorAll(".tabs").forEach(tabs => tabs.querySelectorAll("button").forEach(b => b.addEventListener("click", () => {
    const panes = [...tabs.parentElement.querySelectorAll(":scope > .tabpane")];
    tabs.querySelectorAll("button").forEach(x => x.classList.toggle("on", x === b));
    panes.forEach((p, i) => { p.hidden = String(i) !== b.dataset.tab; });
  })));

  // ---- My Team: remember the picked team on this device; the nav "My Team" link goes straight to it
  const MY = "nbaMyTeam";
  const getMy = () => { try { const t = localStorage.getItem(MY); return /^[A-Z]{3}$/.test(t || "") ? t : null; } catch (e) { return null; } };
  const setMy = t => { try { t ? localStorage.setItem(MY, t) : localStorage.removeItem(MY); } catch (e) { /* storage blocked */ } };
  function syncMyTeam() {
    const t = getMy();
    document.querySelectorAll("nav a").forEach(a => {
      const h = a.getAttribute("href") || "";
      if (!a.dataset.base && /(^|\/)team\.html$/.test(h)) a.dataset.base = h;
      if (a.dataset.base) a.setAttribute("href", t ? a.dataset.base.replace(/team\.html$/, `teams/${t}.html`) : a.dataset.base);
    });
    document.querySelectorAll(".tpick").forEach(a => a.classList.toggle("mine", a.dataset.team === t));
    document.querySelectorAll("button.myteam").forEach(b => {
      const on = b.dataset.team === t;
      b.classList.toggle("on", on);
      b.textContent = on ? "★ My team" : "☆ Make this my team";
    });
    const note = document.getElementById("mypick");
    if (note && t) note.innerHTML = `Your team: <a href="teams/${t}.html"><b>${esc(t)}</b> →</a> Pick another to change it.`;
  }
  document.querySelectorAll(".tpick").forEach(a => a.addEventListener("click", () => setMy(a.dataset.team)));
  document.querySelectorAll("button.myteam").forEach(b => b.addEventListener("click", () => {
    setMy(getMy() === b.dataset.team ? null : b.dataset.team); syncMyTeam();
  }));
  document.querySelectorAll("select.teamjump").forEach(s => s.addEventListener("change", () => {
    if (/^[A-Z]{2,4}$/.test(s.value)) location.href = `${s.value}.html`;   // team abbreviations only
  }));
  syncMyTeam();

  const NBA = window.NBA = {};
  const axis = extra => Object.assign({gridcolor: C.grid, zerolinecolor: C.axis, linecolor: C.axis,
    tickfont: {color: C.muted}, title: {font: {color: C.text2}}}, extra);
  const plotLayout = (extra) => Object.assign({paper_bgcolor: "rgba(0,0,0,0)", plot_bgcolor: "rgba(0,0,0,0)",
    font: {color: C.text2, family: "Inter, Segoe UI, sans-serif"}, margin: {l: 60, r: 20, t: 44, b: 52},
    hoverlabel: {bgcolor: "#050913", bordercolor: C.axis, font: {color: C.text}},
    legend: {bgcolor: "rgba(0,0,0,0)", font: {color: C.text2}}}, extra);
  const title = t => ({text: t.toUpperCase(), x: 0.01, xanchor: "left", font: {family: "Oswald, Arial Narrow, sans-serif", size: 17, color: C.text}});

  // ---- Player Rankings
  NBA.playersPage = function () {
    const P = window.PLAYERS, F = window.META.fields;
    const cols = [["rank", "#"], ["name", "Player"], ["team", "Tm"], ["pos_group", "Pos"], ["tier", "Tier"],
      ["best_player", "Best"], ["offense_score", "Off"], ["defense_score", "Def"], ["impact_score", "Imp"],
      ["two_way_score", "2-Way"], ["most_valuable", "MV"], ["pos_rank", "Pos#"], ["gp", "G"], ["mpg", "MPG"],
      ["pts_pg", "PTS"], ["rapm", "RAPM"], ["status", "Status"]];
    const heatCols = new Set(["best_player", "offense_score", "defense_score", "impact_score", "two_way_score", "most_valuable"]);
    const $ = id => document.getElementById(id);
    [...new Set(P.map(p => p.team).filter(Boolean))].sort().forEach(t => $("team").add(new Option(t, t)));
    Object.entries(F).forEach(([k, v]) => $("sort").add(new Option("Sort: " + v, k)));
    $("sort").value = "best_player";
    let sortKey = "best_player", asc = false;
    // Sorting by a stat that isn't a default column adds that stat as a column (after "Best") so the
    // values are visible, not just the order. "#" is the position in the current sort.
    const SCORE = new Set([...heatCols, "workload_score"]);
    const PCT = new Set(["ts_pct", "usg_pct", "tov_pct", "team_load"]);
    const SIGNED = new Set(["bpm", "obpm", "dbpm", "rapm", "rapm_o", "rapm_d", "xrapm", "mrapm", "on_off", "impact_ensemble", "darko_dpm", "shot_selection", "shot_making"]);
    const fmtStat = (k, v) => {
      if (v == null) return "—";
      if (SCORE.has(k)) return chip(v, f1(v));
      if (PCT.has(k)) return (100 * v).toFixed(1) + "%";
      if (SIGNED.has(k)) return `<span class="${v > 0 ? "pos" : v < 0 ? "neg" : ""}">${(v >= 0 ? "+" : "") + v.toFixed(k.startsWith("rapm") || k === "mrapm" ? 2 : 1)}</span>`;
      if (k === "ws_per_48" || k === "impact_disagreement") return v.toFixed(3);
      if (["gp", "pos_rank", "age", "total_min"].includes(k)) return Math.round(v);
      return f1(v);
    };
    const viewCols = () => {
      if (cols.some(([k]) => k === sortKey) || !Object.hasOwn(F, sortKey)) return cols;
      const i = cols.findIndex(([k]) => k === "best_player") + 1;
      return [...cols.slice(0, i), [sortKey, F[sortKey], true], ...cols.slice(i)];
    };
    function header(view) {
      $("ptable").tHead.innerHTML = "<tr>" + view.map(([k, h, extra]) =>
        `<th data-k="${esc(k)}" class="${k === sortKey ? (asc ? "asc" : "desc") + " sorted" : ""}${extra ? " added" : ""}">${esc(h)}</th>`).join("") + "</tr>";
      $("ptable").tHead.querySelectorAll("th").forEach(th => th.addEventListener("click", () => {
        if (th.dataset.k === "rank") return;
        asc = sortKey === th.dataset.k ? !asc : th.dataset.k === "name";
        sortKey = th.dataset.k;
        if ([...$("sort").options].some(o => o.value === sortKey)) $("sort").value = sortKey;
        render();
      }));
    }
    function render() {
      const q = $("q").value.toLowerCase();
      let rows = P.filter(p => (!$("qual").checked || p.qualified) && (!q || p.name.toLowerCase().includes(q)) &&
        (!$("team").value || p.team === $("team").value) && (!$("pos").value || p.pos_group === $("pos").value) &&
        (!$("conf").value || p.conference === $("conf").value));
      rows.sort((a, b) => { const x = a[sortKey], y = b[sortKey];
        if (x == null) return 1; if (y == null) return -1; return (x > y ? 1 : x < y ? -1 : 0) * (asc ? 1 : -1); });
      $("count").textContent = rows.length + " players" + (sortKey !== "best_player" && F[sortKey] ? ` · sorted by ${F[sortKey]}` : "");
      const view = viewCols();
      header(view);
      $("ptable").tBodies[0].innerHTML = rows.map((p, i) => "<tr>" + view.map(([k]) => {
        const v = p[k], cls = k === sortKey ? " sorted" : "";
        if (k === "rank") return `<td class="rkc">${i + 1}</td>`;
        if (k === "name") return `<td class="l${cls}"><span class="pl">${avatar(p)}<a href="players/${p.player_key}.html">${esc(v)}</a></span></td>`;
        if (k === "team") return `<td class="l${cls}">${teamCell(v)}</td>`;
        if (k === "tier") return `<td>${v ? `<span class="tier ${TIER[v] || ""}">${esc(v)}</span>` : ""}</td>`;
        if (k === "status") return `<td class="muted">${v === "OK" ? "" : esc(v)}</td>`;
        if (typeof v === "number" || v == null && F[k]) return `<td class="${cls.trim()}">${fmtStat(k, v)}</td>`;
        return `<td class="${cls.trim()}">${esc(v ?? "")}</td>`;
      }).join("") + "</tr>").join("");
    }
    const qs = new URLSearchParams(location.search);          // shareable: players.html?sort=ts_pct&team=BOS
    if (qs.get("sort") && (Object.hasOwn(F, qs.get("sort")) || cols.some(([k]) => k === qs.get("sort")))) {
      sortKey = qs.get("sort"); asc = qs.get("asc") === "1";
      if ([...$("sort").options].some(o => o.value === sortKey)) $("sort").value = sortKey;
    }
    if (qs.get("team")) $("team").value = qs.get("team");
    ["q", "team", "pos", "conf", "qual"].forEach(id => $(id).addEventListener("input", render));
    $("sort").addEventListener("change", () => { sortKey = $("sort").value; asc = false; render(); });
    render();
  };

  // ---- Explore
  NBA.explorePage = function () {
    const P = window.PLAYERS, F = window.META.fields, $ = id => document.getElementById(id);
    Object.entries(F).forEach(([k, v]) => { $("x").add(new Option(v, k)); $("y").add(new Option(v, k)); $("size").add(new Option(v, k)); });
    $("x").value = "offense_score"; $("y").value = "defense_score"; $("size").value = "mpg";
    const median = a => { const s = a.filter(v => v != null).sort((p, q) => p - q); return s.length ? s[Math.floor(s.length / 2)] : 0; };
    function draw() {
      const x = $("x").value, y = $("y").value, sz = $("size").value, col = $("color").value;
      const rows = P.filter(p => (!$("qual").checked || p.qualified) && p[x] != null && p[y] != null);
      let groups = [...new Set(rows.map(p => p[col] ?? "—"))].sort();
      if (col === "tier") groups = Object.keys(TIER_COLOR).filter(g => groups.includes(g));
      const sv = rows.map(p => sz ? (p[sz] ?? 0) : 1), lo = Math.min(...sv), hi = Math.max(...sv);
      const traces = groups.map((g, i) => { const R = rows.filter(p => (p[col] ?? "—") === g);
        return {type: "scatter", mode: "markers", name: String(g), x: R.map(p => p[x]), y: R.map(p => p[y]),
          text: R.map(p => `<b>${esc(p.name)}</b> ${p.team}<br>${F[x]}: ${f1(p[x])}<br>${F[y]}: ${f1(p[y])}` + (sz ? `<br>${F[sz]}: ${f1(p[sz])}` : "")),
          hovertemplate: "%{text}<extra></extra>",
          marker: {size: R.map(p => sz ? 7 + 18 * ((p[sz] ?? lo) - lo) / ((hi - lo) || 1) : 10), opacity: .9,
                   color: col === "tier" ? TIER_COLOR[g] : C.cat[i % C.cat.length], line: {width: 1.5, color: C.panel}}}; });
      const mx = median(rows.map(p => p[x])), my = median(rows.map(p => p[y]));
      Plotly.react("plot", traces, plotLayout({xaxis: axis({title: {text: F[x], font: {color: C.text2}}}),
        yaxis: axis({title: {text: F[y], font: {color: C.text2}}}),
        shapes: [{type: "line", xref: "x", yref: "paper", x0: mx, x1: mx, y0: 0, y1: 1, line: {color: C.axis, width: 1.2}},
                 {type: "line", xref: "paper", yref: "y", x0: 0, x1: 1, y0: my, y1: my, line: {color: C.axis, width: 1.2}}]}),
        {displaylogo: false, responsive: true});
    }
    ["x", "y", "size", "color", "qual"].forEach(id => $(id).addEventListener("change", draw));
    draw();
  };

  // ---- Head-to-Head
  NBA.h2hPage = function () {
    const P = window.PLAYERS, H = window.META.h2h, $ = id => document.getElementById(id);
    const byName = Object.fromEntries(P.map(p => [p.name.toLowerCase(), p]));
    const top = P.filter(p => p.qualified).sort((a, b) => (b.best_player ?? 0) - (a.best_player ?? 0));
    top.forEach(p => $("names").appendChild(new Option(p.name)));
    const params = new URLSearchParams(location.search);
    $("a").value = params.get("a") || top[0].name; $("b").value = params.get("b") || top[1].name;
    const fmt = (v, f) => { if (v == null) return "—";
      if (f.includes("%}")) return (100 * v).toFixed(1) + "%"; if (f.includes("+")) return (v >= 0 ? "+" : "") + v.toFixed(f.includes(".2f") ? 2 : 1);
      if (f.includes(".3f")) return v.toFixed(3); return v.toFixed(1); };
    const side = (p, cls, win) => `<div class="mside ${cls}${win ? " win" : ""}" style="--tc:${tcolor(p.team)}">` +
      `<span class="av lg" style="--tc:${tcolor(p.team)}"><span class="ini">${esc(ini(p.name))}</span>` +
      (p.player_id ? `<img src="${shotUrl(p.player_id)}" alt="" onerror="this.remove()">` : "") + `</span>` +
      `<div><div class="nm">${esc(p.name)}</div><div class="sub">${teamCell(p.team)} · ${esc(p.tier || "")}</div></div>` +
      `<div class="scr">${f1(p.best_player)}</div></div>`;
    function render() {
      const A = byName[$("a").value.toLowerCase()], B = byName[$("b").value.toLowerCase()];
      if (!A || !B) return;
      let wa = 0, wb = 0;
      const rows = H.map(h => { const a = A[h.col], b = B[h.col]; let ea = "", eb = "";
        if (a != null && b != null && a !== b) { if ((a - b) * h.dir > 0) { ea = "win a"; wa++; } else { eb = "win b"; wb++; } }
        const pa = A.pct[h.col], pb = B.pct[h.col];
        return `<tr><td class="${ea}">${fmt(a, h.fmt)}</td><td class="muted">${pa == null ? "" : pa.toFixed(0)}</td>` +
               `<td class="cat">${h.label}</td><td class="muted">${pb == null ? "" : pb.toFixed(0)}</td><td class="${eb}">${fmt(b, h.fmt)}</td></tr>`; });
      const ba = A.best_player ?? 0, bb = B.best_player ?? 0;
      $("matchup").innerHTML = side(A, "a", ba >= bb) + `<div class="vs">VS</div>` + side(B, "b", bb > ba);
      $("htable").tBodies[0].innerHTML = `<tr><th>${esc(A.name)}</th><th>pct</th><th></th><th>pct</th><th>${esc(B.name)}</th></tr>` + rows.join("");
      $("verdict").textContent = ba >= bb ? `${A.name} is the better player (+${(ba - bb).toFixed(1)}) and wins ${wa} of ${wa + wb} categories`
                                          : `${B.name} is the better player (+${(bb - ba).toFixed(1)}) and wins ${wb} of ${wa + wb} categories`;
      const sw = p => { const e = H.map(h => [h.label, p.pct[h.col]]).filter(e => e[1] != null).sort((x, y) => y[1] - x[1]);
        return `<div><b>${esc(p.name)}</b><br><span class="muted">Strengths</span> ${e.slice(0, 3).map(x => `${x[0]} (${x[1].toFixed(0)})`).join(", ")}` +
               `<br><span class="muted">Weaknesses</span> ${e.slice(-3).reverse().map(x => `${x[0]} (${x[1].toFixed(0)})`).join(", ")}</div>`; };
      $("sw").innerHTML = sw(A) + sw(B);
      $("warn").textContent = [A, B].filter(p => p.status && p.status !== "OK").map(p => `⚠ ${p.name}: ${p.status}`).join("  ");
      const labels = H.map(h => h.label);
      Plotly.react("pctplot", [
        {type: "bar", orientation: "h", name: A.name, y: labels, x: H.map(h => A.pct[h.col]), marker: {color: C.cat[0], cornerradius: 3},
         hovertemplate: `${esc(A.name)} · %{y}: %{x:.0f}th pct<extra></extra>`},
        {type: "bar", orientation: "h", name: B.name, y: labels, x: H.map(h => B.pct[h.col]), marker: {color: C.cat[1], cornerradius: 3},
         hovertemplate: `${esc(B.name)} · %{y}: %{x:.0f}th pct<extra></extra>`}],
        plotLayout({barmode: "group", bargap: 0.3, bargroupgap: 0.12, title: title("League percentiles"),
                    xaxis: axis({range: [0, 100]}), yaxis: axis({autorange: "reversed", gridcolor: "rgba(0,0,0,0)"}),
                    legend: {orientation: "h", y: 1.06, x: 1, xanchor: "right", font: {color: C.text2}}, height: 640,
                    shapes: [{type: "line", x0: 50, x1: 50, yref: "paper", y0: 0, y1: 1, line: {color: C.axis, width: 1.2}}]}),
        {displaylogo: false, responsive: true});
    }
    ["a", "b"].forEach(id => $(id).addEventListener("change", render));
    render();
  };
  // ---- Weights Studio: re-rank players live with your own weights (scoring in studio_core.js)
  // ---- Trade machine
  NBA.gamesPage = function () {
    const G = window.GAMES_DATA, X = window.GAMES, $ = id => document.getElementById(id);
    const startHash = decodeURIComponent(location.hash);  // read before the matchup tool rewrites the hash
    if (!G) { $("slate").innerHTML = '<p class="muted">No games data for this snapshot.</p>'; return; }
    window.META = window.META || {}; window.META.teams = window.META.teams || Object.fromEntries(
      Object.keys(G.colors).map(t => [t, [G.colors[t], G.logos[t]]]));
    const C = G.C, TT = G.teams, codes = Object.keys(TT).sort(), valid = new Set(codes);
    $("gsd").textContent = C.sd;
    const sgn = (v, d) => { const s = (+v).toFixed(d ?? 1); return +s === 0 ? (0).toFixed(d ?? 1) : (v > 0 ? "+" : "") + s; };
    const pct = p => Math.round(100 * p) + "%";
    const favLine = (h, a, margin) => Math.abs(margin) < 0.05 ? "Pick'em" : margin > 0 ? `${h} −${margin.toFixed(1)}` : `${a} −${(-margin).toFixed(1)}`;
    const mktLine = (h, a, s) => s == null ? "—" : s === 0 ? "Pick'em" : s < 0 ? `${h} −${(-s).toFixed(1)}` : `${a} −${s.toFixed(1)}`;
    const tipTime = iso => { if (!iso) return ""; const d = new Date(iso); return isNaN(d) ? "" :
      d.toLocaleTimeString([], {hour: "numeric", minute: "2-digit"}); };
    const roster = {}; G.roster.forEach(p => { (roster[p.t] = roster[p.t] || []).push(p); });
    const byKey = Object.fromEntries(G.roster.map(p => [p.k, p]));
    const outToday = new Set(Object.values(G.injuries).flat().filter(r => r.out && r.k).map(r => r.k));
    const d0 = new Date(G.date + "T12:00:00");
    $("gnote").textContent = `${d0.toLocaleDateString([], {weekday: "long", month: "short", day: "numeric"})} · ` +
      `${G.slate.length} game${G.slate.length === 1 ? "" : "s"} · ratings through ${G.through} · injury report as of the morning update` +
      (G.props.length && !G.exact ? " · props ≈ season averages (box scores unavailable today)" : "");

    // ---- slate
    const STATS = [["pts", "PTS"], ["reb", "REB"], ["ast", "AST"], ["fg3m", "3PM"], ["pra", "PRA"]];
    const injList = t => {
      const L = G.injuries[t] || [];
      const out = L.filter(r => r.out).map(r => `${esc(r.n)}${r.c != null && Math.abs(r.c) >= 0.05 ?
        ` <span class="${r.c > 0 ? "neg" : "pos"}">${sgn(-r.c)}</span>` : ""}`);
      const q = L.filter(r => !r.out).map(r => `${esc(r.n)} <span class="muted">(${esc(r.s)})</span>`);
      return (out.length ? `<div><b>${esc(t)} out:</b> ${out.join(", ")}</div>` : "") +
        (q.length ? `<div class="muted">${esc(t)} listed: ${q.join(", ")}</div>` : "");
    };
    function card(g) {
      const ph = g.p, pa = 1 - ph, m = -g.spread;
      const side = (t, p, b2b, sc) => `<div class="gside"><span class="glogo">${teamCell(t)}</span>` +
        `<span class="gp">${pct(p)}</span><span class="gs">${sc.toFixed(0)}</span>${b2b ? '<span class="tag">2nd night</span>' : ""}</div>`;
      const inj = injList(g.a) + injList(g.h);
      const healthy = g.ph != null && Math.abs(g.ph - g.p) >= 0.01 ?
        `<div class="muted">Full strength: ${esc(g.h)} ${pct(g.ph)} → with absences ${pct(g.p)}</div>` : "";
      const mk = g.mkt && C.market ? `<div class="gl"><span class="k">Market${g.mkt.src ? " · " + esc(g.mkt.src) : ""}</span>` +
        `<span>${mktLine(g.h, g.a, g.mkt.spread)}</span><span>O/U ${g.mkt.total ?? "—"}</span>` +
        `<span>${g.mkt.p != null ? esc(g.h) + " " + pct(g.mkt.p) : ""}</span></div>` : "";
      const nprops = G.props.filter(r => r.g === g.id).length;
      return `<div class="gc card" style="--th:${tcolor(g.h)};--ta:${tcolor(g.a)}"><div class="gtop">` +
        `${side(g.a, pa, g.b2ba, g.sa)}<div class="gmid"><span class="at">@</span><span class="muted">${tipTime(g.start)}</span></div>${side(g.h, ph, g.b2bh, g.sh)}</div>` +
        `<div class="pbar"><i style="width:${(100 * pa).toFixed(1)}%;background:var(--ta)"></i><i style="width:${(100 * ph).toFixed(1)}%;background:var(--th)"></i></div>` +
        `<div class="gl"><span class="k">Model</span><span><b>${favLine(g.h, g.a, m)}</b></span><span>Total <b>${g.total.toFixed(1)}</b></span>` +
        `<span>${esc(g.h)} ${pct(g.p)}</span></div>${mk}` +
        (inj || healthy ? `<div class="ginj">${inj}${healthy}</div>` : "") +
        `<div class="gbtn">${nprops ? `<button class="wbtn" data-props="${esc(g.id)}">Player props ▾</button>` : ""}` +
        `<button class="wbtn" data-mt="${esc(g.a)}@${esc(g.h)}"${g.b2bh ? ' data-bh="1"' : ""}${g.b2ba ? ' data-ba="1"' : ""}>Matchup tool</button></div>` +
        `<div class="gprops" id="gp-${esc(g.id)}" hidden></div></div>`;
    }
    function propsPanel(gid) {
      const rows = G.props.filter(r => r.g === gid);
      const cell = (r, s) => { const v = r[s]; if (!v || v[0] == null) return "<td>—</td>";
        return `<td class="pc" data-id="${r.id}" data-s="${s}"><b>${v[0].toFixed(1)}</b><small>${v[1]}–${v[2]}</small></td>`; };
      const opts = rows.map(r => `<option value="${r.id}">${esc(r.n)} (${esc(r.t)})</option>`).join("");
      return `<div class="lcheck"><select class="lp">${opts}</select><select class="ls">${STATS.map(([s, l]) => `<option value="${s}">${l}</option>`).join("")}</select>` +
        `<input class="ll" type="number" step="0.5" min="0" aria-label="Line"><span class="lout"></span></div>` +
        `<div class="tablewrap"><table class="data props"><thead><tr><th>Player</th><th>MIN</th>${STATS.map(([, l]) => `<th>${l}</th>`).join("")}</tr></thead><tbody>` +
        rows.map(r => `<tr><td class="l">${avatar({team: r.t, name: r.n, player_id: r.id})} ${esc(r.n)} <span class="muted">${esc(r.t)}</span></td>` +
          `<td>${r.min.toFixed(0)}</td>${STATS.map(([s]) => cell(r, s)).join("")}</tr>`).join("") +
        `</tbody></table></div><p class="cap">Projection and ${Math.round(100 * C.interval)}% range. Click a number (or use the boxes) to price any line.</p>`;
    }
    function wireProps(box) {
      const lp = box.querySelector(".lp"), ls = box.querySelector(".ls"), ll = box.querySelector(".ll"), lo = box.querySelector(".lout");
      const byId = Object.fromEntries(G.props.map(r => [String(r.id), r]));
      const upd = (setLine) => {
        const r = byId[lp.value], s = ls.value, v = r && r[s];
        if (!v || v[0] == null) { lo.textContent = "no projection"; return; }
        if (setLine || ll.value === "") ll.value = (Math.floor(v[3] ?? v[0]) + 0.5).toFixed(1);
        const line = +ll.value, d = C.disp[s] ?? 1, po = X.pOver(line, v[0], d), pp = X.pPush(line, v[0], d);
        lo.innerHTML = `Over ${line}: <b>${pct(po)}</b> · Under: <b>${pct(1 - po - pp)}</b>${pp > 0.005 ? ` · push ${pct(pp)}` : ""}` +
          ` <span class="muted">(projection ${v[0].toFixed(1)}, season avg ${v[3] ?? "—"})</span>`;
      };
      lp.addEventListener("change", () => upd(true)); ls.addEventListener("change", () => upd(true));
      ll.addEventListener("input", () => upd(false));
      box.querySelectorAll("td.pc").forEach(td => td.addEventListener("click", () => {
        lp.value = td.dataset.id; ls.value = td.dataset.s; upd(true); }));
      upd(true);
    }
    $("slate").innerHTML = G.slate.length ? G.slate.map(card).join("") :
      '<p class="muted">No games today. The matchup tool below still works for any two teams.</p>';
    $("slate").querySelectorAll("button[data-props]").forEach(b => b.addEventListener("click", () => {
      const box = $("gp-" + b.dataset.props), open = box.hidden;
      if (open && !box.innerHTML) { box.innerHTML = propsPanel(b.dataset.props); wireProps(box); }
      box.hidden = !open; b.closest(".gc").classList.toggle("open", open);
      b.textContent = open ? "Player props ▴" : "Player props ▾";
    }));
    $("slate").querySelectorAll("button[data-mt]").forEach(b => b.addEventListener("click", () => {
      const [a, h] = b.dataset.mt.split("@");
      setMatchup(a, h, {bh: !!b.dataset.bh, ba: !!b.dataset.ba});
      $("matchup").scrollIntoView({behavior: "smooth"});
    }));

    // ---- matchup tool
    let out = new Set();
    ["ma", "mh"].forEach(id => { const s = $(id); s.add(new Option(id === "ma" ? "Away team…" : "Home team…", ""));
      codes.forEach(c => s.add(new Option(`${c} · ${TT[c].name || c}`, c))); s.addEventListener("change", () => { applyToday(); mrun(); }); });
    ["mn", "mbh", "mba"].forEach(id => $(id).addEventListener("change", mrun));
    function applyToday() { out = new Set([...outToday].filter(k => byKey[k] && [$("ma").value, $("mh").value].includes(byKey[k].t))); }
    function setMatchup(a, h, f) { $("ma").value = a; $("mh").value = h; $("mn").checked = !!(f && f.n);
      $("mbh").checked = !!(f && f.bh); $("mba").checked = !!(f && f.ba); applyToday(); mrun(); }
    const strengthMode = C.mode === "strength";
    const adj = t => strengthMode ? X.strengthAdj(roster[t] || [], out, C) :
      [...out].filter(k => byKey[k] && byKey[k].t === t).reduce((s, k) => s - X.cost(byKey[k], TT[t].games, C), 0);
    const pcost = (p, t) => strengthMode ? -X.strengthAdj(roster[t] || [], new Set([p.k]), C) : X.cost(p, TT[t].games, C);
    function col(t) {
      const rows = (roster[t] || []).slice(0, 13).map(p => { const c = pcost(p, t), on = out.has(p.k);
        return `<li class="${on ? "on" : ""}"><label><input type="checkbox" data-k="${esc(p.k)}"${on ? " checked" : ""}>` +
          `<span class="pl">${avatar({team: t, name: p.n, player_id: p.id})}<span class="nm">${esc(p.n)}<small>${f1(p.mpg)} ${strengthMode ? "min expected" : "mpg"} · ${p.gp ?? 0} gp</small></span></span></label>` +
          `<span class="tv ${c > 0.05 ? "neg" : c < -0.05 ? "pos" : ""}" title="Team rating change if he sits (points per 100)">${sgn(-c)}</span></li>`; }).join("");
      return `<div class="tcol" style="--tc:${tcolor(t)}"><div class="th">${teamCell(t)}<span class="muted">${esc(TT[t].name || "")}</span></div><ul class="roster">${rows}</ul></div>`;
    }
    function mrun() {
      const a = $("ma").value, h = $("mh").value;
      if (!valid.has(a) || !valid.has(h) || a === h) { $("mres").innerHTML = '<p class="muted">Pick two different teams.</p>'; $("mcols").innerHTML = "";
        history.replaceState(null, "", "#"); return; }
      const o = {neutral: $("mn").checked, b2bH: $("mbh").checked, b2bA: $("mba").checked};
      const full = X.gameLine(TT[h], TT[a], G.lg, C, o);
      const L = X.gameLine(TT[h], TT[a], G.lg, C, Object.assign({adjH: adj(h), adjA: adj(a)}, o));
      const big = (t, p, sc) => `<div class="mbig" style="--tc:${tcolor(t)}">${teamCell(t)}<b>${pct(p)}</b><span>${sc.toFixed(0)} pts</span></div>`;
      $("mres").innerHTML = `<div class="mrow">${big(a, 1 - L.p, L.ptsA)}<div class="mmid"><div>${favLine(h, a, L.margin)}</div>` +
        `<div class="muted">Total ${L.total.toFixed(1)}</div>` +
        (Math.abs(full.p - L.p) >= 0.005 ? `<div class="muted">Full strength: ${esc(h)} ${pct(full.p)}, ${favLine(h, a, full.margin)}</div>` : "") +
        `</div>${big(h, L.p, L.ptsH)}</div><div class="pbar" style="--th:${tcolor(h)};--ta:${tcolor(a)}"><i style="width:${(100 * (1 - L.p)).toFixed(1)}%;background:var(--ta)"></i>` +
        `<i style="width:${(100 * L.p).toFixed(1)}%;background:var(--th)"></i></div>`;
      $("mcols").innerHTML = col(a) + col(h);
      $("mcols").querySelectorAll("input[type=checkbox]").forEach(cb => cb.addEventListener("change", () => {
        if (cb.checked) out.add(cb.dataset.k); else out.delete(cb.dataset.k); mrun(); }));
      const fl = (o.neutral ? "n" : "") + (o.b2bH ? "h" : "") + (o.b2bA ? "a" : "");
      history.replaceState(null, "", "#m=" + encodeURIComponent(`${a}@${h}|${[...out].join(",")}|${fl}`));
    }
    $("mreset").addEventListener("click", () => { out = new Set(); mrun(); });
    $("mshare").addEventListener("click", () => { navigator.clipboard && navigator.clipboard.writeText(location.href);
      $("mcopied").textContent = "Link copied."; });
    const hm = decodeURIComponent((location.hash.match(/^#m=(.*)$/) || [])[1] || "");
    if (hm) {
      const [teamsS, keys, fl] = hm.split("|"), [a, h] = (teamsS || "").split("@");
      if (valid.has(a) && valid.has(h)) {
        $("ma").value = a; $("mh").value = h; $("mn").checked = (fl || "").includes("n");
        $("mbh").checked = (fl || "").includes("h"); $("mba").checked = (fl || "").includes("a");
        out = new Set((keys || "").split(",").filter(k => Object.hasOwn(byKey, k) && [a, h].includes(byKey[k].t)));
        mrun();
      }
    } else if (G.slate.length) setMatchup(G.slate[0].a, G.slate[0].h, {bh: G.slate[0].b2bh, ba: G.slate[0].b2ba});
    else mrun();

    // ---- results: index in G.results (newest first), box scores in data/box/<date>.js loaded on demand
    const RES = G.results || [], resById = Object.fromEntries(RES.map(g => [g.id, g]));
    const days = [...new Set(RES.map(g => g.d))];
    const fmtDay = d => new Date(d + "T12:00:00").toLocaleDateString([], {weekday: "short", month: "short", day: "numeric"});
    const loadBox = d => new Promise((ok, bad) => {
      if (window.BOX && window.BOX[d]) { ok(window.BOX[d]); return; }
      const s = document.createElement("script"); s.src = `data/box/${d}.js`;
      s.onload = () => (window.BOX && window.BOX[d] ? ok(window.BOX[d]) : bad()); s.onerror = bad;
      document.head.appendChild(s);
    });
    const perLabel = i => i < 4 ? String(i + 1) : i === 4 ? "OT" : `${i - 3}OT`;
    function rcard(g, showDay) {
      const hw = g.sh > g.sa, ot = Math.max(0, (g.qh || []).length - 4);
      const side = (t, sc, win) => `<div class="gside${win ? " win" : ""}"><span class="glogo">${teamCell(t)}</span><span class="gp">${sc}</span></div>`;
      const ls = (g.qh || []).length ? `<table class="lscore"><thead><tr><th></th>${g.qh.map((_, i) => `<th>${perLabel(i)}</th>`).join("")}<th>T</th></tr></thead><tbody>` +
        [[g.a, g.qa, g.sa], [g.h, g.qh, g.sh]].map(([t, q, sc]) => `<tr><td>${esc(t)}</td>${(q || []).map(v => `<td>${v ?? ""}</td>`).join("")}<td><b>${sc}</b></td></tr>`).join("") +
        "</tbody></table>" : "";
      const P = g.pick;
      const pk = P ? `<div class="gl"><span class="k">Our pick</span><span>${esc(P.fav)} ${pct(Math.max(P.p, 1 - P.p))} · ${favLine(g.h, g.a, -P.spread)}</span>` +
        `<span class="${P.ok ? "pos" : "neg"}">${P.ok ? "✓" : "✗"} winner</span><span class="muted">margin off by ${P.err.toFixed(1)}</span></div>` : "";
      return `<div class="gc card rc" id="r-${esc(g.id)}" style="--th:${tcolor(g.h)};--ta:${tcolor(g.a)}"><div class="gtop">${side(g.a, g.sa, !hw)}` +
        `<div class="gmid">${showDay ? `<span class="muted">${fmtDay(g.d)}</span>` : ""}<span class="at">@</span><span class="muted">Final${ot ? (ot === 1 ? "/OT" : `/${ot}OT`) : ""}</span></div>` +
        `${side(g.h, g.sh, hw)}</div>${ls}${pk}<div class="gbtn"><button class="wbtn" data-box="${esc(g.id)}">Box score ▾</button></div>` +
        `<div class="gprops" id="bx-${esc(g.id)}" hidden></div></div>`;
    }
    function boxTable(B, gid, t) {
      const bg = B.games[gid], rows = (bg && bg.p[t]) || [], tot = (bg && bg.t[t]) || [];
      const ci = Object.fromEntries(B.cols.map((c, i) => [c, i + 4])), ti = Object.fromEntries(B.tcols.map((c, i) => [c, i]));
      const S = ["min", "pts", "reb", "ast", "stl", "blk", "tov", "fg", "fg3", "ft", "oreb", "pf", "pm"];
      const cell = (get, c) => c === "fg" ? `${get("fgm")}-${get("fga")}` : c === "fg3" ? `${get("fg3m")}-${get("fg3a")}` :
        c === "ft" ? `${get("ftm")}-${get("fta")}` : c === "pts" ? `<b>${get("pts")}</b>` : get(c) ?? "—";
      const body = rows.map(r => {
        const nm = r[0] ? `<a href="players/${esc(r[0])}.html">${esc(r[2])}</a>` : esc(r[2]);
        const who = `<td class="l"><span class="pl">${avatar({team: t, name: r[2], player_id: r[1]})}${nm}${r[3] ? "<sup>*</sup>" : ""}</span></td>`;
        if (typeof r[4] === "string") return `<tr class="dnp">${who}<td colspan="${S.length}" class="l muted">${esc(r[4])}</td></tr>`;
        const get = c => r[ci[c]];
        return `<tr>${who}${S.map(c => c === "pm" ? `<td class="${get("pm") > 0 ? "pos" : get("pm") < 0 ? "neg" : ""}">${get("pm") > 0 ? "+" : ""}${get("pm") ?? "—"}</td>` :
          `<td>${cell(get, c)}</td>`).join("")}</tr>`;
      }).join("");
      const T = c => tot[ti[c]];
      const foot = `<tr class="tot"><td class="l">Team</td>${S.map(c => c === "min" || c === "pm" ? "<td></td>" : `<td>${cell(T, c)}</td>`).join("")}</tr>`;
      return `<div class="tablewrap"><table class="data box"><thead><tr><th>${teamCell(t)}</th><th>MIN</th><th>PTS</th><th>REB</th><th>AST</th><th>STL</th>` +
        `<th>BLK</th><th>TOV</th><th>FG</th><th>3PT</th><th>FT</th><th>OREB</th><th>PF</th><th>+/-</th></tr></thead><tbody>${body}${foot}</tbody></table></div>`;
    }
    function toggleBox(gid, scroll) {
      const g = resById[gid], box = $("bx-" + gid), btn = $("rlist").querySelector(`button[data-box="${CSS.escape(gid)}"]`);
      if (!g || !box) return;
      const open = box.hidden;
      box.hidden = !open; box.closest(".gc").classList.toggle("open", open);
      if (btn) btn.textContent = open ? "Box score ▴" : "Box score ▾";
      if (open && !box.innerHTML) {
        box.innerHTML = '<p class="muted">Loading…</p>';
        loadBox(g.d).then(B => { box.innerHTML = boxTable(B, gid, g.a) + boxTable(B, gid, g.h) +
          '<p class="cap">* started. Minutes are whole minutes (ESPN box score).</p>'; })
          .catch(() => { box.innerHTML = '<p class="muted">Box score unavailable.</p>'; });
      }
      if (open && scroll) box.closest(".gc").scrollIntoView({behavior: "smooth", block: "start"});
    }
    const rd = $("rdate"), rt = $("rteam");
    function rrender(openId) {
      const team = rt.value, i = days.indexOf(rd.value);
      const list = team ? RES.filter(g => g.h === team || g.a === team) : RES.filter(g => g.d === rd.value);
      rd.disabled = !!team; $("rprev").disabled = !!team || i >= days.length - 1; $("rnext").disabled = !!team || i <= 0;
      if (team) { const w = list.filter(g => (g.h === team) === (g.sh > g.sa)).length; $("rnote").textContent = `${w}-${list.length - w} in ${list.length} games, newest first`; }
      else $("rnote").textContent = `${list.length} game${list.length === 1 ? "" : "s"}`;
      $("rlist").innerHTML = list.map(g => rcard(g, !!team)).join("");
      $("rlist").querySelectorAll("button[data-box]").forEach(b => b.addEventListener("click", () => toggleBox(b.dataset.box)));
      if (openId) toggleBox(openId, true);
    }
    if (RES.length) {
      days.forEach(d => rd.add(new Option(fmtDay(d), d)));
      codes.forEach(c => rt.add(new Option(`${c} · ${TT[c].name || c}`, c)));
      rd.addEventListener("change", () => rrender()); rt.addEventListener("change", () => rrender());
      $("rprev").addEventListener("click", () => { rd.value = days[Math.min(days.length - 1, days.indexOf(rd.value) + 1)]; rrender(); });
      $("rnext").addEventListener("click", () => { rd.value = days[Math.max(0, days.indexOf(rd.value) - 1)]; rrender(); });
      const hg = (startHash.match(/^#g=(.+)$/) || [])[1], ht = (startHash.match(/^#t=([A-Z]{2,3})$/) || [])[1];
      if (hg && resById[hg]) { rd.value = resById[hg].d; rrender(hg); }
      else { if (ht && valid.has(ht)) rt.value = ht; rd.value = days[0]; rrender(); }
    } else {
      $("rlist").innerHTML = '<p class="muted">No box scores stored yet.</p>';
      $("results").querySelector(".rctl").hidden = true;
    }

    // ---- track record
    const R = G.record, B = G.backtest;
    let rec = "";
    if (R && R.n) {
      const M = R.market;
      rec += `<div class="cards"><div class="card"><div class="k">Live since ${esc(R.first)}</div><div class="v">${R.n}</div><div class="s">games scored</div></div>` +
        `<div class="card"><div class="k">Picks right</div><div class="v">${pct(R.accuracy)}</div><div class="s">Brier ${R.brier.toFixed(3)}</div></div>` +
        `<div class="card"><div class="k">Margin error</div><div class="v">${R.margin_mae.toFixed(1)}</div><div class="s">points per game${M ? ` · market ${M.margin_mae_mkt.toFixed(1)}` : ""}</div></div>` +
        (M ? `<div class="card"><div class="k">Closer than the market</div><div class="v">${M.spread_closer}–${M.spread_mkt_closer}</div><div class="s">on the margin · totals ${M.total_closer}–${M.total_mkt_closer}</div></div>` : "") + "</div>";
    } else rec += `<p class="muted">The live record starts with the first stored slate: games are scored the morning after they finish, against the market line stored before tip-off.</p>`;
    if (B && B.games) {
      const g = B.games;
      rec += `<p class="cap">Backtest (every game predicted from the snapshot of its own day; scored on the ${g.n_test} games from ${esc(g.split)} to ${esc(g.last)}, no injury data): ` +
        `Brier <b>${g.brier.toFixed(3)}</b> vs ${g.brier_rec.toFixed(3)} for "better record wins" and ${g.brier_home.toFixed(3)} for "home team"; margin RMSE ${g.margin_rmse.toFixed(1)} vs ${g.margin_rmse_zero.toFixed(1)} for pick'em; totals MAE ${g.total_mae.toFixed(1)} vs ${g.total_mae_lg.toFixed(1)} for the league average.` +
        (B.props ? ` Props (${B.props.n_test.toLocaleString()} player-games): MAE ${STATS.map(([s, l]) => `${l} ${B.props.stats[s].mae.toFixed(2)} vs ${B.props.stats[s].mae_avg.toFixed(2)}`).join(", ")} for the season average, so about level with it: minutes and news are the real edge.` : "") + "</p>";
    }
    $("grec").innerHTML = rec;
  };

  NBA.tradePage = function () {
    const T = window.TRADE, S = window.SIM, $ = id => document.getElementById(id);
    if (!T) { $("tcols").innerHTML = '<p class="muted">The trade machine needs a schedule and a season simulation; neither is available for this snapshot.</p>'; return; }
    window.META = window.META || {}; window.META.teams = window.META.teams || Object.fromEntries(
      Object.keys(T.colors).map(t => [t, [T.colors[t], T.logos[t]]]));
    const codes = T.teams.map(t => t.team), valid = new Set(codes);
    const byKey = {}; T.players.forEach(p => { byKey[p.k] = {key: p.k, team: p.t, name: p.n, player_id: p.id, mpg: p.mpg, x: p.x, salary: p.salary, bp: p.bp, pos: p.pos}; });
    const usd = v => v == null ? "—" : "$" + (v / 1e6).toFixed(1) + "M";
    const sgn = (v, d) => { const s = (+v).toFixed(d ?? 1); return +s === 0 ? (0).toFixed(d ?? 1) : (v > 0 ? "+" : "") + s; };
    const cls = v => v > 0.05 ? "pos" : v < -0.05 ? "neg" : "";
    let picks = [null, null, null];          // team codes (third optional)
    let moves = {};                          // player key -> destination team
    const before = S.simulate(T, {}, T.sims), beforeBy = Object.fromEntries(before.map(r => [r.team, r]));

    ["ta", "tb", "tc"].forEach((id, i) => {
      const sel = $(id);
      if (i === 2) sel.add(new Option("— no third team —", ""));
      else sel.add(new Option("Pick a team…", ""));
      codes.forEach(c => sel.add(new Option(`${c} · ${T.names[c] || c}`, c)));
      sel.addEventListener("change", () => { picks[i] = sel.value || null; prune(); render(); });
    });
    const inTrade = () => [...new Set(picks.filter(Boolean))];
    function prune() {           // drop moves whose player or destination left the trade
      const set = new Set(inTrade());
      for (const [k, to] of Object.entries(moves)) if (!set.has(byKey[k].team) || !set.has(to) || to === byKey[k].team) delete moves[k];
    }
    function defaultDest(team) { const o = inTrade().filter(t => t !== team); return o.length ? o[0] : null; }

    function roster(team) {
      const others = inTrade().filter(t => t !== team);
      const rows = T.players.filter(p => p.t === team).slice(0, 15).map(p => {
        const P = byKey[p.k], on = moves[p.k] != null, v = S.playerValue(P, T.C);
        const dest = on && others.length > 1 ? `<select class="dest" data-k="${esc(p.k)}">${others.map(o =>
          `<option value="${esc(o)}"${moves[p.k] === o ? " selected" : ""}>→ ${esc(o)}</option>`).join("")}</select>` :
          on ? `<span class="muted">→ ${esc(moves[p.k])}</span>` : "";
        return `<li class="${on ? "on" : ""}"><label><input type="checkbox" data-k="${esc(p.k)}"${on ? " checked" : ""}>` +
          `<span class="pl">${avatar(P)}<span class="nm">${esc(p.n)}<small>${esc(p.pos || "")} · ${f1(p.mpg)} mpg · ${usd(p.salary)}</small></span></span></label>` +
          `<span class="tv ${cls(v)}" title="Points per 100 this player adds over replacement at his minutes">${sgn(v)}</span>${dest}</li>`;
      }).join("");
      return `<div class="tcol" style="--tc:${tcolor(team)}"><div class="th">${teamCell(team)}<span class="muted">${esc(T.names[team] || "")} · ` +
        `${beforeBy[team] ? `${T.teams.find(t => t.team === team).w}-${T.teams.find(t => t.team === team).l}` : ""}</span></div><ul class="roster">${rows}</ul></div>`;
    }

    function render() {
      const teamsIn = inTrade();
      $("tcols").innerHTML = teamsIn.length ? teamsIn.map(roster).join("") :
        '<p class="muted">Pick two teams (and optionally a third) to start.</p>';
      $("tcols").querySelectorAll("input[type=checkbox]").forEach(cb => cb.addEventListener("change", () => {
        const k = cb.dataset.k;
        if (cb.checked) { const d = defaultDest(byKey[k].team); if (d) moves[k] = d; } else delete moves[k];
        render();
      }));
      $("tcols").querySelectorAll("select.dest").forEach(s => s.addEventListener("change", () => {
        if (valid.has(s.value)) moves[s.dataset.k] = s.value; render();
      }));
      run();
    }

    function run() {
      const list = Object.entries(moves).map(([key, to]) => ({key, to}));
      const teamsIn = inTrade();
      history.replaceState(null, "", list.length || teamsIn.length ? "#t=" + encodeURIComponent(teamsIn.join(",") + "|" + list.map(m => m.key + ">" + m.to).join(",")) : "#");
      if (!list.length) { $("tsum").innerHTML = ""; $("tres").innerHTML = '<p class="muted">Tick players to move them. Each change re-simulates the rest of the season.</p>'; return; }
      const delta = S.tradeDelta(byKey, list, T.C), sal = S.salaryCheck(byKey, list, T.C);
      const t0 = performance.now(), after = S.simulate(T, delta, T.sims), ms = Math.round(performance.now() - t0);
      const afterBy = Object.fromEntries(after.map(r => [r.team, r]));
      $("tsum").innerHTML = teamsIn.map(t => {
        const s = sal[t] || {out: 0, in: 0, ok: true}, d = delta[t] || 0;
        const ins = list.filter(m => m.to === t).map(m => esc(byKey[m.key].name)).join(", ") || "nothing";
        const outs = list.filter(m => byKey[m.key].team === t).map(m => esc(byKey[m.key].name)).join(", ") || "nothing";
        return `<div class="card tcard" style="--tc:${tcolor(t)}"><div class="k">${esc(t)} gets</div><div class="s">${ins}</div>` +
          `<div class="k" style="margin-top:8px">${esc(t)} sends</div><div class="s">${outs}</div>` +
          `<div class="tline">Rating <b class="${cls(d)}">${sgn(d)}</b> per 100 · Salary out ${usd(s.out)} / in ${usd(s.in)} ` +
          `${s.ok ? '<span class="ok">✓ salaries work</span>' : '<span class="warn">⚠ over 125% + $0.25M</span>'}</div></div>`;
      }).join("");
      const row = t => { const b = beforeBy[t], a = afterBy[t];
        const cell = (k, d, suf) => `<td>${b[k].toFixed(d)}${suf} → <b>${a[k].toFixed(d)}${suf}</b> <span class="${cls(a[k] - b[k])}">(${sgn(a[k] - b[k], d)})</span></td>`;
        return `<tr><td class="l">${teamCell(t)}</td>${cell("proj_w", 1, "")}${cell("playoff_pct", 0, "%")}${cell("title_pct", 1, "%")}</tr>`; };
      const ripple = codes.filter(t => !teamsIn.includes(t))
        .map(t => [t, afterBy[t].title_pct - beforeBy[t].title_pct, afterBy[t].playoff_pct - beforeBy[t].playoff_pct])
        .sort((x, y) => Math.abs(y[2]) + Math.abs(y[1]) - Math.abs(x[2]) - Math.abs(x[1]))[0];
      $("tres").innerHTML = `<div class="tablewrap"><table class="data"><thead><tr><th>Team</th><th>Projected wins</th><th>Playoffs</th><th>Title</th></tr></thead>` +
        `<tbody>${teamsIn.map(row).join("")}</tbody></table></div>` +
        `<p class="cap">${T.sims.toLocaleString()} simulated seasons before and after, with the same random draws, so the change is the trade, not luck (${ms} ms).` +
        (ripple ? ` Biggest ripple elsewhere: ${esc(ripple[0])} playoffs ${sgn(ripple[2], 0)} pts, title ${sgn(ripple[1], 1)} pts.` : "") + "</p>";
    }

    // restore: #t=SAS,DET|key>DET,key2>SAS   or   ?team=SAS
    const q = new URLSearchParams(location.search).get("team");
    const h = decodeURIComponent((location.hash.match(/^#t=(.*)$/) || [])[1] || "");
    if (h) {
      const [ts, ms] = h.split("|");
      (ts || "").split(",").filter(t => valid.has(t)).slice(0, 3).forEach((t, i) => { picks[i] = t; });
      (ms || "").split(",").forEach(m => { const [k, to] = m.split(">");
        if (Object.hasOwn(byKey, k) && valid.has(to)) moves[k] = to; });
    } else if (q && valid.has(q)) picks[0] = q;
    ["ta", "tb", "tc"].forEach((id, i) => { $(id).value = picks[i] || ""; });
    prune();
    $("reset").addEventListener("click", () => { moves = {}; render(); });
    $("share").addEventListener("click", () => { navigator.clipboard && navigator.clipboard.writeText(location.href);
      $("copied").textContent = "Link copied."; });
    render();
  };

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
      $("wtable").tHead.innerHTML = "<tr><th>#</th><th>Δ</th><th>Player</th><th>Tm</th><th>Your score</th><th>Default</th>" +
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

/* ---- header search: players, teams, pages. data/search.js loads on first use; ranking in search_core.js.
   "/" focuses it; #q=<text> pre-fills it (used by the screenshot check). */
(function () {
  const box = document.querySelector("header .search");
  if (!box || !window.SearchCore) return;
  const input = box.querySelector("input"), list = box.querySelector(".sres"), btn = box.querySelector(".sbtn");
  const root = document.body.dataset.root || "";
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  const ini = n => String(n || "").replace(/\./g, "").split(/\s+/).filter(w => /^[A-Za-z]/.test(w)).slice(0, 2).map(w => w[0]).join("").toUpperCase();
  let data = null, pending = null, hits = [], sel = -1;
  const load = () => pending || (pending = new Promise(res => {
    if (window.SEARCH) return res();
    const s = document.createElement("script");
    s.src = root + "data/search.js"; s.onload = s.onerror = () => res();
    document.head.appendChild(s);
  }).then(() => { data = window.SEARCH || null; }));
  const icon = it => {
    const tm = (data && data.teams) || {};
    if (it.k === "p") {
      const img = it.i ? `<img src="https://cdn.nba.com/headshots/nba/latest/260x190/${it.i}.png" alt="" loading="lazy" onerror="this.remove()">` : "";
      return `<span class="av sm" style="--tc:${(tm[it.a] || ["#2a3757"])[0]}"><span class="ini">${esc(ini(it.n))}</span>${img}</span>`;
    }
    if (it.k === "t") {
      const lg = (tm[it.a] || [])[1];
      return `<span class="lgx">${lg ? `<img src="${lg}" alt="" loading="lazy" onerror="this.remove()">` : ""}</span>`;
    }
    return `<span class="lgx pg">›</span>`;
  };
  const sub = it => it.k === "p" ? esc(it.a) + (it.s ? " · " + esc(it.s) : "") : it.k === "t" ? "Team" : "Page";
  function render() {
    const q = input.value.trim();
    list.innerHTML = hits.length
      ? hits.map((it, i) => `<li class="${i === sel ? "on" : ""}"><a href="${root}${it.u}">${icon(it)}<span><b>${esc(it.n)}</b><small>${sub(it)}</small></span></a></li>`).join("")
      : (q ? `<li class="none">${data ? "No player, team or page matches" : "Search is unavailable"}</li>` : "");
    list.hidden = !q;
  }
  const update = () => load().then(() => {
    hits = data ? window.SearchCore.rank(data.items, input.value, 8) : [];
    sel = hits.length ? 0 : -1; render();
  });
  const open = () => { box.classList.add("open"); input.focus(); };
  const close = () => { box.classList.remove("open"); list.hidden = true; };
  input.addEventListener("input", update);
  input.addEventListener("focus", () => { load(); if (input.value.trim()) update(); });
  input.addEventListener("keydown", e => {
    if ((e.key === "ArrowDown" || e.key === "ArrowUp") && hits.length) {
      e.preventDefault(); sel = (sel + (e.key === "ArrowDown" ? 1 : hits.length - 1)) % hits.length; render();
    } else if (e.key === "Enter" && hits[sel]) {
      location.href = root + hits[sel].u;
    } else if (e.key === "Escape") {
      input.value = ""; hits = []; render(); input.blur(); close();
    }
  });
  btn.addEventListener("click", () => box.classList.contains("open") && !input.value ? close() : open());
  document.addEventListener("keydown", e => {
    const tag = (document.activeElement || {}).tagName || "";
    if (e.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(tag)) { e.preventDefault(); open(); }
  });
  document.addEventListener("click", e => { if (!box.contains(e.target)) close(); });
  const m = location.hash.match(/[#&]q=([^&]+)/);
  if (m) { input.value = decodeURIComponent(m[1]); box.classList.add("open"); update(); }
})();

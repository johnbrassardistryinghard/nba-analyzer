/* NBA Season Analyzer — client-side behaviour (no framework). */
(function () {
  const TIER = {"MVP Tier": "t1", "All-NBA": "t2", "All-Star": "t3", "Starter": "t4", "Quality Starter": "t5",
                "Rotation": "t6", "Bench/Developing": "t7"};
  const heat = v => v == null ? "" :
    `background:hsla(${(1.3 * Math.max(0, Math.min(100, v))).toFixed(0)},65%,42%,${(0.25 + 0.5 * Math.abs(v - 50) / 50).toFixed(2)})`;
  const f1 = v => v == null ? "—" : (+v).toFixed(1);
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));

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

  const NBA = window.NBA = {};
  const plotLayout = (extra) => Object.assign({paper_bgcolor: "#171a21", plot_bgcolor: "#171a21",
    font: {color: "#e6e8ee", family: "Inter, Segoe UI, sans-serif"}, margin: {l: 56, r: 20, t: 40, b: 48},
    xaxis: {gridcolor: "#262b36", zerolinecolor: "#262b36"}, yaxis: {gridcolor: "#262b36", zerolinecolor: "#262b36"},
    legend: {bgcolor: "rgba(0,0,0,0)"}}, extra);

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
    $("ptable").tHead.innerHTML = "<tr>" + cols.map(([k, h]) => `<th data-k="${k}">${h}</th>`).join("") + "</tr>";
    $("ptable").tHead.querySelectorAll("th").forEach(th => th.addEventListener("click", () => {
      asc = sortKey === th.dataset.k ? !asc : th.dataset.k === "name" || th.dataset.k === "rank";
      sortKey = th.dataset.k; render();
    }));
    function render() {
      const q = $("q").value.toLowerCase();
      let rows = P.filter(p => (!$("qual").checked || p.qualified) && (!q || p.name.toLowerCase().includes(q)) &&
        (!$("team").value || p.team === $("team").value) && (!$("pos").value || p.pos_group === $("pos").value) &&
        (!$("conf").value || p.conference === $("conf").value));
      rows.sort((a, b) => { const x = a[sortKey], y = b[sortKey];
        if (x == null) return 1; if (y == null) return -1; return (x > y ? 1 : x < y ? -1 : 0) * (asc ? 1 : -1); });
      $("count").textContent = rows.length + " players";
      $("ptable").tBodies[0].innerHTML = rows.map(p => "<tr>" + cols.map(([k]) => {
        let v = p[k];
        if (k === "name") return `<td><a href="players/${p.player_key}.html">${esc(v)}</a></td>`;
        if (k === "tier") return `<td>${v ? `<span class="tier ${TIER[v] || ""}">${esc(v)}</span>` : ""}</td>`;
        if (k === "status") return `<td class="muted">${v === "OK" ? "" : esc(v)}</td>`;
        if (typeof v === "number") return `<td style="${heatCols.has(k) ? heat(v) : ""}">${["rank", "pos_rank", "gp"].includes(k) ? v : (k === "rapm" ? (v >= 0 ? "+" : "") + v.toFixed(2) : f1(v))}</td>`;
        return `<td>${esc(v ?? "")}</td>`;
      }).join("") + "</tr>").join("");
    }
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
      const groups = [...new Set(rows.map(p => p[col] ?? "—"))].sort();
      const sv = rows.map(p => sz ? (p[sz] ?? 0) : 1), lo = Math.min(...sv), hi = Math.max(...sv);
      const traces = groups.map(g => { const R = rows.filter(p => (p[col] ?? "—") === g);
        return {type: "scatter", mode: "markers", name: String(g), x: R.map(p => p[x]), y: R.map(p => p[y]),
          text: R.map(p => `<b>${esc(p.name)}</b> ${p.team}<br>${F[x]}: ${f1(p[x])}<br>${F[y]}: ${f1(p[y])}` + (sz ? `<br>${F[sz]}: ${f1(p[sz])}` : "")),
          hovertemplate: "%{text}<extra></extra>",
          marker: {size: R.map(p => sz ? 7 + 18 * ((p[sz] ?? lo) - lo) / ((hi - lo) || 1) : 10), opacity: .85}}; });
      const mx = median(rows.map(p => p[x])), my = median(rows.map(p => p[y]));
      Plotly.react("plot", traces, plotLayout({xaxis: {title: F[x], gridcolor: "#262b36"}, yaxis: {title: F[y], gridcolor: "#262b36"},
        shapes: [{type: "line", xref: "x", yref: "paper", x0: mx, x1: mx, y0: 0, y1: 1, line: {dash: "dash", color: "#8b93a7", width: 1}},
                 {type: "line", xref: "paper", yref: "y", x0: 0, x1: 1, y0: my, y1: my, line: {dash: "dash", color: "#8b93a7", width: 1}}]}),
        {displaylogo: false, responsive: true});
    }
    ["x", "y", "size", "color", "qual"].forEach(id => $(id).addEventListener("change", draw));
    draw();
  };

  // ---- Head-to-Head
  NBA.h2hPage = function () {
    const P = window.PLAYERS, H = window.META.h2h, $ = id => document.getElementById(id);
    const byName = Object.fromEntries(P.map(p => [p.name.toLowerCase(), p]));
    P.filter(p => p.qualified).sort((a, b) => (b.best_player ?? 0) - (a.best_player ?? 0))
      .forEach(p => $("names").appendChild(new Option(p.name)));
    const top = P.filter(p => p.qualified).sort((a, b) => (b.best_player ?? 0) - (a.best_player ?? 0));
    const params = new URLSearchParams(location.search);
    $("a").value = params.get("a") || top[0].name; $("b").value = params.get("b") || top[1].name;
    const fmt = (v, f) => { if (v == null) return "—";
      if (f.includes("%}")) return (100 * v).toFixed(1) + "%"; if (f.includes("+")) return (v >= 0 ? "+" : "") + v.toFixed(f.includes(".2f") ? 2 : 1);
      if (f.includes(".3f")) return v.toFixed(3); return v.toFixed(1); };
    function render() {
      const A = byName[$("a").value.toLowerCase()], B = byName[$("b").value.toLowerCase()];
      if (!A || !B) return;
      let wa = 0, wb = 0;
      const rows = H.map(h => { const a = A[h.col], b = B[h.col]; let ea = "", eb = "";
        if (a != null && b != null && a !== b) { if ((a - b) * h.dir > 0) { ea = "win"; wa++; } else { eb = "win"; wb++; } }
        const pa = A.pct[h.col], pb = B.pct[h.col];
        return `<tr><td class="${ea}">${fmt(a, h.fmt)}</td><td class="muted">${pa == null ? "" : pa.toFixed(0)}</td><td>${ea ? "◀" : ""}</td>` +
               `<td class="cat">${h.label}</td><td>${eb ? "▶" : ""}</td><td class="muted">${pb == null ? "" : pb.toFixed(0)}</td><td class="${eb}">${fmt(b, h.fmt)}</td></tr>`; });
      $("htable").tBodies[0].innerHTML = `<tr><th>${esc(A.name)}</th><th>pct</th><th></th><th></th><th></th><th>pct</th><th>${esc(B.name)}</th></tr>` + rows.join("");
      const ba = A.best_player ?? 0, bb = B.best_player ?? 0;
      $("verdict").textContent = ba >= bb ? `${A.name} is the better player (+${(ba - bb).toFixed(1)}), wins ${wa} of ${wa + wb} categories`
                                          : `${B.name} is the better player (+${(bb - ba).toFixed(1)}), wins ${wb} of ${wa + wb} categories`;
      const sw = p => { const e = H.map(h => [h.label, p.pct[h.col]]).filter(e => e[1] != null).sort((x, y) => y[1] - x[1]);
        return `<div><b>${esc(p.name)}</b><br>Strengths: ${e.slice(0, 3).map(x => `${x[0]} (${x[1].toFixed(0)})`).join(", ")}` +
               `<br>Weaknesses: ${e.slice(-3).reverse().map(x => `${x[0]} (${x[1].toFixed(0)})`).join(", ")}</div>`; };
      $("sw").innerHTML = sw(A) + sw(B);
      $("warn").textContent = [A, B].filter(p => p.status && p.status !== "OK").map(p => `⚠ ${p.name}: ${p.status}`).join("  ");
      const labels = H.map(h => h.label);
      Plotly.react("pctplot", [
        {type: "bar", orientation: "h", name: A.name, y: labels, x: H.map(h => A.pct[h.col]), marker: {color: "#4f8cff"}},
        {type: "bar", orientation: "h", name: B.name, y: labels, x: H.map(h => B.pct[h.col]), marker: {color: "#f5a524"}}],
        plotLayout({barmode: "group", title: "League percentiles", xaxis: {range: [0, 100], gridcolor: "#262b36"},
                    yaxis: {autorange: "reversed"}, height: 620}), {displaylogo: false, responsive: true});
    }
    ["a", "b"].forEach(id => $(id).addEventListener("change", render));
    render();
  };
})();

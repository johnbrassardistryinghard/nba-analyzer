/* NBA Season Analyzer: Charts page, "Build your own" view. Shared helpers come from site.js (NBA.u), which loads first. */
(function () {
  const NBA = window.NBA, {TIER, C, TIER_COLOR, f1, esc, chip, teams, tcolor, shotUrl, ini, avatar, teamCell, sortable, fitCharts, logoOverlay, getMy, setMy, syncMyTeam, axis, plotLayout, title} = NBA.u;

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
})();

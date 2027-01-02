/* NBA Season Analyzer: Head-to-Head page. Shared helpers come from site.js (NBA.u), which loads first. */
(function () {
  const NBA = window.NBA, {TIER, C, TIER_COLOR, f1, esc, chip, teams, tcolor, shotUrl, ini, avatar, teamCell, sortable, fitCharts, logoOverlay, getMy, setMy, syncMyTeam, axis, plotLayout, title} = NBA.u;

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
                    xaxis: axis({range: [0, 100]}), yaxis: axis({autorange: "reversed", gridcolor: "rgba(0,0,0,0)", automargin: true}),
                    legend: {orientation: "h", y: -0.05, yanchor: "top", x: 0, font: {color: C.text2}}, height: 640,
                    shapes: [{type: "line", x0: 50, x1: 50, yref: "paper", y0: 0, y1: 1, layer: "below", line: {color: C.axis, width: 1.2}}]}),
        {displaylogo: false, responsive: true});
    }
    ["a", "b"].forEach(id => $(id).addEventListener("change", render));
    render();
  };
})();

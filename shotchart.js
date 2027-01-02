/* Shot charts: one renderer for player pages (season hexes vs league) and box scores (every shot of a game).
   Coordinates are ESPN feet: x 0-50 across the court (hoop at 25), y from the hoop toward half court (baseline at
   -5.25). The hoop is drawn at the top. Court lines are NBA dimensions: 16 ft lane to the free-throw line 15 ft from
   the backboard (y 13.75), 6 ft free-throw circle, 4 ft restricted arc, 3-pt arc 23.75 ft with straight 22 ft corners
   (up to y 8.95).
   Hex rows come from model/shot_chart.py::payload: [cx, cy, att, made, lg_pct, diff], diff = FG% vs league pulled
   toward 0 by a few attempts (color); the hex is drawn smaller when it holds few shots (size).
   Pure helpers (court, hexColor, hexScale, hexShapes, spread, dotTraces) are exported for tests/test_shot_chart.py
   (node); draw* need Plotly and NBA.u (site.js). */
(function (root) {
  const BASE_Y = -5.25, FT_Y = 13.75, CORNER_Y = Math.sqrt(23.75 * 23.75 - 22 * 22);   // 8.95
  const LINE = "#3a4868", NEUTRAL = [74, 86, 112], HOT = [57, 135, 229], COLD = [208, 59, 59];

  function arc(cx, cy, r, a0, a1, n) {
    const pts = [];
    for (let i = 0; i <= n; i++) {
      const a = a0 + (a1 - a0) * i / n;
      pts.push([cx + r * Math.cos(a), cy + r * Math.sin(a)]);
    }
    return pts;
  }
  const path = pts => "M " + pts.map(p => p[0].toFixed(2) + "," + p[1].toFixed(2)).join(" L ");

  // court line shapes (Plotly layout.shapes, data coordinates)
  function court(ymax) {
    const line = {color: LINE, width: 1.6}, s = [];
    const add = (pts, extra) => s.push(Object.assign({type: "path", path: path(pts), line, layer: "below"}, extra || {}));
    add([[0, BASE_Y], [50, BASE_Y]]);                                             // baseline
    add([[0, BASE_Y], [0, ymax]]); add([[50, BASE_Y], [50, ymax]]);             // sidelines
    add([[17, BASE_Y], [17, FT_Y], [33, FT_Y], [33, BASE_Y]]);                    // lane
    add(arc(25, FT_Y, 6, 0, Math.PI, 24));                                        // free-throw circle (top half)
    add([[22, -1.25], [28, -1.25]]);                                              // backboard
    add(arc(25, 0, 0.75, 0, 2 * Math.PI, 20));                                    // rim
    add([[21, -1.25], [21, 0]].concat(arc(25, 0, 4, Math.PI, 0, 24), [[29, 0], [29, -1.25]]));   // restricted area
    const a0 = Math.atan2(CORNER_Y, -22), a1 = Math.atan2(CORNER_Y, 22);
    add([[3, BASE_Y], [3, CORNER_Y]].concat(arc(25, 0, 23.75, a0, a1, 60), [[47, CORNER_Y], [47, BASE_Y]]));  // 3-pt
    return s;
  }

  // diff (FG% vs league, fraction) -> color: blue above the league, red below, slate at par; clipped at +-clip
  function hexColor(diff, clip) {
    const t = Math.max(-1, Math.min(1, (diff || 0) / clip));
    const to = t >= 0 ? HOT : COLD, a = Math.abs(t);
    const c = NEUTRAL.map((v, i) => Math.round(v + (to[i] - v) * a));
    return `rgb(${c[0]},${c[1]},${c[2]})`;
  }

  // share of the full hex drawn: sqrt(att / ref), between 0.35 and 1 (ref: the 90th percentile of the hexes' attempts)
  function hexScale(att, ref) {
    return Math.max(0.35, Math.min(1, Math.sqrt(att / Math.max(ref, 1))));
  }

  function hexRef(rows) {
    const a = rows.map(r => r[2]).sort((x, y) => x - y);
    return a.length ? Math.max(3, a[Math.min(a.length - 1, Math.floor(0.9 * a.length))]) : 3;
  }

  // one filled pointy-top hexagon per row, and the hover points at the centers
  function hexShapes(data) {
    const ref = hexRef(data.rows), shapes = [], hx = [], hy = [], text = [];
    for (const [cx, cy, att, made, lg, diff] of data.rows) {
      const r = data.size * hexScale(att, ref) * 0.96;
      const pts = [0, 1, 2, 3, 4, 5].map(k => {
        const a = Math.PI / 180 * (60 * k - 30);
        return [cx + r * Math.cos(a), cy + r * Math.sin(a)];
      });
      pts.push(pts[0]);
      shapes.push({type: "path", path: path(pts) + " Z", fillcolor: hexColor(diff, data.clip), line: {width: 0},
                   layer: "above"});
      hx.push(cx); hy.push(cy);
      text.push(`${made}/${att} (${Math.round(100 * made / att)}%)<br>League here ${Math.round(100 * lg)}%`);
    }
    return {shapes, hx, hy, text, ref};
  }

  // shots on the same whole-foot spot are spread on a small circle so each one shows
  function spread(shots) {
    const seen = {};
    return shots.map(s => {
      const k = s[1] + "," + s[2], n = seen[k] = (seen[k] || 0) + 1;
      if (n === 1) return [s[1], s[2]];
      const a = n * 2.399963, r = 0.32 * Math.sqrt(n - 1);           // golden-angle spiral
      return [s[1] + r * Math.cos(a), s[2] + r * Math.sin(a)];
    });
  }

  const clock = s => s == null ? "" : `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  const qname = q => q <= 4 ? `Q${q}` : `OT${q - 4}`;

  // box score: shots [rowIdx, x, y, made, pa, period, clock_s]; names[rowIdx]; hl = rowIdx to highlight (or -1 = all)
  function dotTraces(shots, names, color, hl) {
    const xy = spread(shots), tr = [];
    for (const made of [1, 0]) {
      const idx = shots.map((s, i) => i).filter(i => !!shots[i][3] === !!made);
      tr.push({
        type: "scatter", mode: "markers", name: made ? "Made" : "Missed", hoverinfo: "text",
        x: idx.map(i => xy[i][0]), y: idx.map(i => xy[i][1]),
        text: idx.map(i => { const s = shots[i];
          return `${names[s[0]] || "Unknown"}<br>${qname(s[5])} ${clock(s[6])} · ${s[4]}PT ${s[3] ? "made" : "missed"}`; }),
        marker: made ? {symbol: "circle", size: 9, color, line: {color: "#050913", width: 1}}
                     : {symbol: "x-thin-open", size: 8, color: "#a4afc6", line: {width: 2}},
        selectedpoints: hl >= 0 ? idx.map((i, j) => [shots[i][0] === hl, j]).filter(p => p[0]).map(p => p[1]) : null,
        selected: {marker: {opacity: 1}}, unselected: {marker: {opacity: 0.12}},
      });
    }
    return tr;
  }

  function layout(ymax, extra) {
    const U = root.NBA && root.NBA.u;
    const base = U ? U.plotLayout({}) : {};
    return Object.assign(base, {
      margin: {l: 4, r: 4, t: 4, b: 4}, showlegend: false, dragmode: false, hovermode: "closest",
      xaxis: {range: [-0.6, 50.6], visible: false, fixedrange: true},
      yaxis: {range: [ymax, BASE_Y - 0.6], visible: false, fixedrange: true, scaleanchor: "x", scaleratio: 1},
      shapes: court(ymax),
    }, extra || {});
  }

  const height = (el, ymax) => Math.round((el.clientWidth || 480) * (ymax - BASE_Y + 1.2) / 51.2) + 8;
  const CONFIG = {displayModeBar: false, responsive: true};

  function drawHex(el, data) {
    const h = hexShapes(data), L = layout(data.ymax);
    L.shapes = L.shapes.concat(h.shapes);
    L.height = height(el, data.ymax);
    const pts = {type: "scatter", mode: "markers", x: h.hx, y: h.hy, text: h.text, hoverinfo: "text",
                 marker: {size: 14, color: "rgba(0,0,0,0)"}};
    const pct = Math.round(100 * data.clip);
    const bar = {type: "scatter", mode: "markers", x: [null], y: [null], hoverinfo: "skip",
                 marker: {color: [0], cmin: -pct, cmax: pct, showscale: true,
                          colorscale: [[0, hexColor(-1, 1)], [0.5, hexColor(0, 1)], [1, hexColor(1, 1)]],
                          colorbar: {orientation: "h", x: 0.5, xanchor: "center", y: -0.02, yanchor: "top",
                                     thickness: 8, len: 0.6, ticksuffix: "", tickvals: [-pct, 0, pct],
                                     ticktext: [`\u2212${pct}`, "league", `+${pct}`], tickfont: {size: 11}}}};
    L.margin = {l: 4, r: 4, t: 4, b: 44};
    L.height += 40;
    Plotly.react(el, [pts, bar], L, CONFIG);
  }

  function drawShots(el, shots, names, color, hl, ymax) {
    const L = layout(ymax || 32);
    L.height = height(el, ymax || 32);
    Plotly.react(el, dotTraces(shots, names, color, hl), L, CONFIG);
  }

  const api = {court, hexColor, hexScale, hexRef, hexShapes, spread, dotTraces, drawHex, drawShots};
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.SHOTCHART = api;
})(typeof self !== "undefined" ? self : this);

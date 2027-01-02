/* NBA Season Analyzer: Player Rankings page. Shared helpers come from site.js (NBA.u), which loads first. */
(function () {
  const NBA = window.NBA, {TIER, C, TIER_COLOR, f1, esc, chip, teams, tcolor, shotUrl, ini, avatar, teamCell, sortable, fitCharts, logoOverlay, getMy, setMy, syncMyTeam, axis, plotLayout, title} = NBA.u;

  // ---- Player Rankings
  NBA.playersPage = function () {
    const P = window.PLAYERS, F = window.META.fields;
    // two views of the same list: each has its own columns and starts sorted by its own score
    const VIEWS = {
      best: {sort: "best_player", cols: [["rank", "#"], ["name", "Player"], ["team", "Tm"], ["pos_group", "Pos"], ["tier", "Tier"],
        ["best_player", "Best"], ["offense_score", "Off"], ["defense_score", "Def"], ["impact_score", "Imp"],
        ["two_way_score", "2-Way"], ["most_valuable", "MV"], ["pos_rank", "Pos#"], ["gp", "G"], ["mpg", "MPG"],
        ["pts_pg", "PTS"], ["rapm", "RAPM"], ["status", "Status"]]},
      value: {sort: "most_valuable", cols: [["rank", "#"], ["name", "Player"], ["team", "Tm"], ["most_valuable", "Most Valuable"],
        ["best_player", "Best Player"], ["vorp", "VORP"], ["ws", "WS"], ["on_off", "On-off"], ["team_load", "Team load"],
        ["team_win_pct", "Team W%"], ["availability", "Avail."]]},
    };
    let view = "best", cols = VIEWS.best.cols;
    const TEXT = new Set(["name", "team", "pos_group", "tier", "status"]);   // left-aligned columns, header and cells
    const heatCols = new Set(["best_player", "offense_score", "defense_score", "impact_score", "two_way_score", "most_valuable"]);
    const $ = id => document.getElementById(id);
    [...new Set(P.map(p => p.team).filter(Boolean))].sort().forEach(t => $("team").add(new Option(t, t)));
    Object.entries(F).forEach(([k, v]) => $("sort").add(new Option("Sort: " + v, k)));
    $("sort").value = "best_player";
    let sortKey = "best_player", asc = false;
    // Sorting by a stat that isn't a default column adds that stat as a column (after "Best") so the
    // values are visible, not just the order. "#" is the position in the current sort.
    const SCORE = new Set([...heatCols, "workload_score"]);
    const PCT = new Set(["ts_pct", "usg_pct", "tov_pct", "team_load", "team_win_pct", "availability"]);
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
      const i = cols.findIndex(([k]) => k === VIEWS[view].sort) + 1;
      return [...cols.slice(0, i), [sortKey, F[sortKey], true], ...cols.slice(i)];
    };
    function header(shown) {
      $("ptable").tHead.innerHTML = "<tr>" + shown.map(([k, h, extra]) =>
        `<th data-k="${esc(k)}" class="${TEXT.has(k) ? "l " : ""}${k === sortKey ? (asc ? "asc" : "desc") + " sorted" : ""}${extra ? " added" : ""}">${esc(h)}</th>`).join("") + "</tr>";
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
      $("count").textContent = rows.length + " players" + (sortKey !== VIEWS[view].sort && F[sortKey] ? ` · sorted by ${F[sortKey]}` : "");
      const shown = viewCols();
      header(shown);
      $("ptable").tBodies[0].innerHTML = rows.map((p, i) => "<tr>" + shown.map(([k]) => {
        const v = p[k], cls = k === sortKey ? " sorted" : "";
        if (k === "rank") return `<td class="rkc">${i + 1}</td>`;
        if (k === "name") return `<td class="l${cls}"><span class="pl">${avatar(p)}<a href="players/${p.player_key}.html">${esc(v)}</a></span></td>`;
        if (k === "team") return `<td class="l${cls}">${teamCell(v)}</td>`;
        if (k === "pos_group") return `<td class="l${cls}">${esc(v ?? "")}</td>`;
        if (k === "tier") return `<td class="l">${v ? `<span class="tier ${TIER[v] || ""}">${esc(v)}</span>` : ""}</td>`;
        if (k === "status") return `<td class="l muted">${v === "OK" ? "" : esc(v)}</td>`;
        if (typeof v === "number" || v == null && F[k]) return `<td class="${cls.trim()}">${fmtStat(k, v)}</td>`;
        return `<td class="${cls.trim()}">${esc(v ?? "")}</td>`;
      }).join("") + "</tr>").join("");
    }
    function setView(v) {
      view = v; cols = VIEWS[v].cols; sortKey = VIEWS[v].sort; asc = false; $("sort").value = sortKey;
      $("view").querySelectorAll("button").forEach(b => b.classList.toggle("on", b.dataset.view === v));
      document.querySelectorAll("p.cap[data-view]").forEach(c => { c.hidden = c.dataset.view !== v; });
    }
    $("view").querySelectorAll("button").forEach(b => b.addEventListener("click", () => {
      setView(b.dataset.view); render();
      history.replaceState(null, "", view === "best" ? location.pathname : "?view=" + view);
    }));
    const qs = new URLSearchParams(location.search);          // shareable: players.html?sort=ts_pct&team=BOS or ?view=value
    if (Object.hasOwn(VIEWS, qs.get("view") || "")) setView(qs.get("view"));
    if (qs.get("sort") && (Object.hasOwn(F, qs.get("sort")) || cols.some(([k]) => k === qs.get("sort")))) {
      sortKey = qs.get("sort"); asc = qs.get("asc") === "1";
      if ([...$("sort").options].some(o => o.value === sortKey)) $("sort").value = sortKey;
    }
    if (qs.get("team")) $("team").value = qs.get("team");
    ["q", "team", "pos", "conf", "qual"].forEach(id => $(id).addEventListener("input", render));
    $("sort").addEventListener("change", () => { sortKey = $("sort").value; asc = false; render(); });
    render();
  };
})();

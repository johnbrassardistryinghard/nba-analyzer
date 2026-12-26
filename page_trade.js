/* NBA Season Analyzer: Trade machine page. Shared helpers come from site.js (NBA.u), which loads first. */
(function () {
  const NBA = window.NBA, {TIER, C, TIER_COLOR, f1, esc, chip, teams, tcolor, shotUrl, ini, avatar, teamCell, sortable, fitCharts, logoOverlay, getMy, setMy, syncMyTeam, axis, plotLayout, title} = NBA.u;

  // ---- Trade machine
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
})();

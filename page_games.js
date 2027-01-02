/* NBA Season Analyzer: Games page. Shared helpers come from site.js (NBA.u), which loads first. */
(function () {
  const NBA = window.NBA, {TIER, C, TIER_COLOR, f1, esc, chip, teams, tcolor, shotUrl, ini, avatar, teamCell, sortable, fitCharts, logoOverlay, getMy, setMy, syncMyTeam, axis, plotLayout, title} = NBA.u;

  // ---- Games: slate, props, matchup tool, results and box scores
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
    const PREV = new Set(G.previews || []);
    const prevLink = id => PREV.has(id) ? `<a class="wbtn" href="games/${encodeURIComponent(id)}.html">Preview</a>` : "";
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
        `<div class="gbtn">${prevLink(g.id)}${nprops ? `<button class="wbtn" data-props="${esc(g.id)}">Player props ▾</button>` : ""}` +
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
        `${side(g.h, g.sh, hw)}</div>${ls}${pk}<div class="gbtn"><button class="wbtn" data-box="${esc(g.id)}">Box score ▾</button>${prevLink(g.id)}</div>` +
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
    // shot charts (static/shotchart.js): one half court per team, a player menu highlights one shooter
    function shotBlock(B, gid, t) {
      const bg = B.games[gid], shots = bg && bg.s && bg.s[t];
      if (!shots || !shots.length || !window.SHOTCHART) return "";
      const rows = bg.p[t] || [], by = {};
      shots.forEach(s => { const o = by[s[0]] = by[s[0]] || [0, 0]; o[0] += s[3]; o[1] += 1; });
      const opts = Object.keys(by).map(Number).filter(i => i >= 0).sort((a, b) => by[b][1] - by[a][1])
        .map(i => `<option value="${i}">${esc(rows[i] ? rows[i][2] : "?")} (${by[i][0]}/${by[i][1]})</option>`).join("");
      const made = shots.filter(s => s[3]).length;
      return `<div class="bxs"><div class="bxsh">${teamCell(t)}<span class="muted">${made}/${shots.length} FG</span>` +
        `<select data-sc="${esc(gid)}" data-team="${esc(t)}" aria-label="Highlight a player"><option value="-1">All players</option>${opts}</select></div>` +
        `<div class="shotchart" data-scg="${esc(gid)}" data-team="${esc(t)}"></div></div>`;
    }
    function drawShotBlocks(B, gid, box) {
      box.querySelectorAll(".shotchart[data-scg]").forEach(el => {
        const t = el.dataset.team, bg = B.games[gid], names = (bg.p[t] || []).map(r => r[2]);
        const sel = box.querySelector(`select[data-sc][data-team="${CSS.escape(t)}"]`);
        const draw = () => SHOTCHART.drawShots(el, bg.s[t], names, tcolor(t), +(sel ? sel.value : -1));
        draw();
        if (sel) sel.addEventListener("change", draw);
      });
    }
    function toggleBox(gid, scroll) {
      const g = resById[gid], box = $("bx-" + gid), btn = $("rlist").querySelector(`button[data-box="${CSS.escape(gid)}"]`);
      if (!g || !box) return;
      const open = box.hidden;
      box.hidden = !open; box.closest(".gc").classList.toggle("open", open);
      if (btn) btn.textContent = open ? "Box score ▴" : "Box score ▾";
      if (open && !box.innerHTML) {
        box.innerHTML = '<p class="muted">Loading…</p>';
        loadBox(g.d).then(B => {
          const sc = shotBlock(B, gid, g.a) + shotBlock(B, gid, g.h);
          box.innerHTML = (sc ? `<div class="bxcharts">${sc}</div><p class="cap">Shot charts: ● made, × missed (ESPN shot ` +
            "spots, to the foot; shots from the same spot are spread a little). Pick a player to highlight his shots.</p>" : "") +
            boxTable(B, gid, g.a) + boxTable(B, gid, g.h) + '<p class="cap">* started. Minutes are whole minutes (ESPN box score).</p>';
          if (sc) drawShotBlocks(B, gid, box);
        })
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

    // ---- walk-forward backtest note (the live report card above it is rendered server-side)
    const B = G.backtest;
    let rec = "";
    if (B && B.games) {
      const g = B.games;
      rec += `<p class="cap">Backtest (every game predicted from the snapshot of its own day; scored on the ${g.n_test} games from ${esc(g.split)} to ${esc(g.last)}, no injury data): ` +
        `Brier <b>${g.brier.toFixed(3)}</b> vs ${g.brier_rec.toFixed(3)} for "better record wins" and ${g.brier_home.toFixed(3)} for "home team"; margin RMSE ${g.margin_rmse.toFixed(1)} vs ${g.margin_rmse_zero.toFixed(1)} for pick'em; totals MAE ${g.total_mae.toFixed(1)} vs ${g.total_mae_lg.toFixed(1)} for the league average.` +
        (B.props ? ` Props (${B.props.n_test.toLocaleString()} player-games): MAE ${STATS.map(([s, l]) => `${l} ${B.props.stats[s].mae.toFixed(2)} vs ${B.props.stats[s].mae_avg.toFixed(2)}`).join(", ")} for the season average, so about level with it: minutes and news are the real edge.` : "") + "</p>";
    }
    $("grec").innerHTML = rec;
  };
})();

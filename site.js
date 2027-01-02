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

  // ---- header menus. Mouse: open on hover (a click keeps the menu open). Touch and keyboard: the button toggles.
  // Escape and a click elsewhere close. Narrow screens: one Menu button shows every group at once (site.css).
  const head = document.querySelector("header.top"), groups = [...document.querySelectorAll("header .navg")];
  const wide = window.matchMedia("(min-width: 901px)"), hover = window.matchMedia("(hover: hover) and (pointer: fine)");
  const setOpen = (g, on, how) => { g.classList.toggle("open", on); g.dataset.how = on ? how || "" : "";
    g.querySelector("button").setAttribute("aria-expanded", String(on)); };
  const closeMenus = except => groups.forEach(g => { if (g !== except) setOpen(g, false); });
  groups.forEach(g => {
    const btn = g.querySelector("button"), links = [...g.querySelectorAll("a")];
    let t = 0;
    g.addEventListener("mouseenter", () => { clearTimeout(t); if (!wide.matches || !hover.matches) return;
      closeMenus(g); if (!g.classList.contains("open")) setOpen(g, true, "hover"); });
    g.addEventListener("mouseleave", () => { if (g.dataset.how === "hover") t = setTimeout(() => setOpen(g, false), 140); });
    btn.addEventListener("click", () => { if (!wide.matches) return;
      if (g.dataset.how === "hover") { g.dataset.how = "click"; return; }
      const on = !g.classList.contains("open"); closeMenus(g); setOpen(g, on, "click"); });
    g.addEventListener("keydown", e => {
      const i = links.indexOf(document.activeElement);
      if (e.key === "Escape") { setOpen(g, false); btn.focus(); }
      else if (wide.matches && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
        e.preventDefault(); if (!g.classList.contains("open")) { closeMenus(g); setOpen(g, true, "click"); }
        links[(i + (e.key === "ArrowDown" ? 1 : links.length - 1) + (i < 0 && e.key === "ArrowUp" ? 1 : 0)) % links.length].focus();
      }
    });
    g.addEventListener("focusout", e => { if (wide.matches && e.relatedTarget && !g.contains(e.relatedTarget) && g.dataset.how === "click") setOpen(g, false); });
  });
  const nbtn = document.querySelector("header .nbtn");
  const setNav = on => { head.classList.toggle("navopen", on); nbtn.setAttribute("aria-expanded", String(on)); };
  if (nbtn) {
    nbtn.addEventListener("click", () => setNav(!head.classList.contains("navopen")));
    document.addEventListener("keydown", e => { if (e.key === "Escape" && head.classList.contains("navopen")) { setNav(false); nbtn.focus(); } });
    wide.addEventListener("change", () => { setNav(false); closeMenus(); });
  }
  // Escape also closes a menu that has no focus inside (opened by hover, or by a click in Safari)
  document.addEventListener("keydown", e => { if (e.key === "Escape") closeMenus(); });
  document.addEventListener("click", e => { if (!e.target.closest("header .navg")) closeMenus();
    if (nbtn && !e.target.closest("#sitenav, .nbtn")) setNav(false); });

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
  // Charts in a hidden tab are skipped (Plotly rejects them) and fitted when the tab opens.
  const fitCharts = () => window.Plotly && document.querySelectorAll(".js-plotly-plot").forEach(el => { if (el.offsetParent) Plotly.Plots.resize(el); });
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
    const ro = new ResizeObserver(entries => entries.some(e => e.contentRect.width) && fitCharts());
    window.addEventListener("load", () => document.querySelectorAll(".js-plotly-plot").forEach(el => ro.observe(el.parentElement)));
  }

  // simple tabs: <div class="tabs"><button data-tab="0">…</button>…</div> followed by .tabpane siblings.
  // With data-hash, a tab's data-name is its link: charts.html#player opens that tab.
  document.querySelectorAll(".tabs").forEach(tabs => {
    const btns = [...tabs.querySelectorAll("button[data-tab]")];
    const panes = [...tabs.parentElement.querySelectorAll(":scope > .tabpane")];
    const show = b => { btns.forEach(x => x.classList.toggle("on", x === b));
      panes.forEach((p, i) => { p.hidden = String(i) !== b.dataset.tab; }); fitCharts(); };
    btns.forEach(b => b.addEventListener("click", () => { show(b);
      if (tabs.hasAttribute("data-hash")) history.replaceState(null, "", "#" + b.dataset.name); }));
    if (tabs.hasAttribute("data-hash")) {
      const go = () => { const b = btns.find(x => "#" + x.dataset.name === location.hash); if (b) show(b); };
      go(); window.addEventListener("hashchange", go);
    }
  });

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
  const title = t => ({text: t, x: 0.01, xanchor: "left", font: {family: "Oswald, Arial Narrow, sans-serif", size: 17, color: C.text}});

  // helpers for the per-page scripts (static/page_*.js), which load after this file
  NBA.u = {TIER, C, TIER_COLOR, f1, esc, chip, teams, tcolor, shotUrl, ini, avatar, teamCell, sortable, fitCharts, logoOverlay, getMy, setMy, syncMyTeam, axis, plotLayout, title};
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

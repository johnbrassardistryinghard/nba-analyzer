/* Header search ranking (no DOM): site.js uses it in the browser, tests/test_standings.py runs it in node.
   items = [{k: "t"|"p"|"g", n: name, a: team abbreviation, u: url}] (build.py search_js); `f` (folded "name abbr")
   is added on first use. */
(function (root) {
  const fold = s => String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
  // score 0 exact name or abbreviation, 1 name starts with the query, 2 a word starts with it, 3 contains every word;
  // then teams before players before pages, then index order (players come best first)
  function rank(items, q, n) {
    const f = fold(q).trim().replace(/\s+/g, " ");
    if (!f) return [];
    const terms = f.split(" ");
    const out = [];
    items.forEach((it, i) => {
      if (it.f === undefined) it.f = fold(`${it.n} ${it.a || ""}`);
      if (!terms.every(t => it.f.includes(t))) return;
      const name = fold(it.n);
      let s = 3;
      if (name === f || (it.a && fold(it.a) === f && it.k === "t")) s = 0;
      else if (name.startsWith(f)) s = 1;
      else if (name.split(/[\s\-'.]+/).some(w => w.startsWith(terms[0]))) s = 2;
      out.push([s, it.k === "t" ? 0 : it.k === "p" ? 1 : 2, i, it]);
    });
    out.sort((a, b) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2]);
    return out.slice(0, n || 8).map(x => x[3]);
  }
  const api = {fold, rank};
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.SearchCore = api;
})(typeof window !== "undefined" ? window : this);

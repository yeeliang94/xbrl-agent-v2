// Alignment check for a screen or prototype. See docs/design.md, "Alignment".
// Paste into the browser's console (or the browser tool's JavaScript runner) on the screen under test.
// It measures where text really starts and ends, then reports near misses: two edges in the same
// container that are 1 to 4 px apart, and items in one row whose centres are 1 to 4 px apart.
// An empty report means no near misses were found. It cannot judge whether an edge should exist.
(() => {
  const NEAR = 4;
  const round = (n) => Math.round(n * 2) / 2;
  const name = (el) => (el.textContent || el.getAttribute("aria-label") || el.tagName).trim().replace(/\s+/g, " ").slice(0, 40);
  const visible = (el) => {
    const s = getComputedStyle(el);
    return s.visibility !== "hidden" && s.display !== "none" && el.getClientRects().length > 0;
  };
  const container = (el) =>
    el.closest("section, aside, dialog, [role=dialog], [popover], .panel, nav, header, main") || document.body;

  // A control (a box with a fill, border or ring, such as a button, field, status label or badge) sits on
  // the edge by its box, so its text is measured by the box. A highlight (a chosen or hovered row) spans
  // most of its container and keeps its text on the edge, so it is measured by its text.
  const drawn = (el) => {
    const s = getComputedStyle(el);
    const clear = (c) => c === "rgba(0, 0, 0, 0)" || c === "transparent";
    const border = parseFloat(s.borderLeftWidth) > 0 && !clear(s.borderLeftColor);
    return !clear(s.backgroundColor) || border || s.boxShadow !== "none";
  };
  const controlBox = (el, box) => {
    const limit = box.getBoundingClientRect().width * 0.6;
    // Text in a table cell is measured by its text: a hovered or chosen figure's box is a highlight.
    if (el.closest("td, th, [role=cell], [role=columnheader]")) return null;
    for (let a = el; a && a !== box; a = a.parentElement) {
      if (drawn(a) && a.getBoundingClientRect().width < limit) return a;
    }
    return null;
  };

  // Each run of text: its real left and right edge, from the text itself, or from its control's box.
  const texts = [];
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, {
    acceptNode: (n) => (n.textContent.trim() && n.parentElement && visible(n.parentElement) ? 1 : 2),
  });
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const range = document.createRange();
    range.selectNodeContents(n);
    const r = range.getClientRects()[0];
    if (!r || r.width === 0) continue;
    const el = n.parentElement;
    const align = getComputedStyle(el).textAlign;
    const box = container(el);
    const ctl = controlBox(el, box);
    const edge = ctl ? ctl.getBoundingClientRect() : r;
    texts.push({ el, box, left: round(edge.left), right: round(edge.right), top: edge.top, bottom: edge.bottom, align, text: name(el) });
  }

  // Fields and dropdowns have no text of their own, but their box is an edge like any control's.
  for (const el of document.querySelectorAll("input:not([type=hidden]), select, textarea")) {
    if (!visible(el)) continue;
    const r = el.getBoundingClientRect();
    texts.push({ el, box: container(el), left: round(r.left), right: round(r.right), top: r.top, bottom: r.bottom, align: "left", text: el.getAttribute("aria-label") || el.name || el.tagName });
  }

  const problems = [];
  const nearMisses = (items, key, label) => {
    const byBox = new Map();
    for (const t of items) (byBox.get(t.box) || byBox.set(t.box, []).get(t.box)).push(t);
    for (const [box, list] of byBox) {
      const edges = [...new Set(list.map((t) => t[key]))].sort((a, b) => a - b);
      for (let i = 1; i < edges.length; i++) {
        const gap = edges[i] - edges[i - 1];
        if (gap > 0 && gap <= NEAR) {
          const a = list.find((t) => t[key] === edges[i - 1]);
          const b = list.find((t) => t[key] === edges[i]);
          problems.push(`${label} ${gap}px apart in "${name(box)}": "${a.text}" at ${edges[i - 1]}, "${b.text}" at ${edges[i]}`);
        }
      }
      // Table columns are start lines of their own, so only text outside table cells is counted.
      const inTable = (t) => t.el.closest("td, th, [role=cell], [role=columnheader]");
      // A start line is where a line of content begins: an item with something else to its left on the
      // same line (the second dropdown in a toolbar) starts no line of its own.
      const starts = list.filter((t) => !inTable(t) && !list.some((o) => o !== t && !inTable(o) && o.left < t.left - NEAR && o.top < t.bottom && o.bottom > t.top));
      const outside = new Set(starts.map((t) => t[key]));
      if (key === "left" && outside.size > 4) problems.push(`${outside.size} different text start lines outside tables in "${name(box)}" (more than 4 needs a reason)`);
      // A table's first column starts on a line the rest of its container already uses.
      if (key === "left" && outside.size) {
        for (const table of new Set(list.filter(inTable).map((t) => t.el.closest("table, [role=grid], [role=table]")))) {
          if (!table) continue;
          const first = Math.min(...list.filter((t) => table.contains(t.el)).map((t) => t.left));
          if (!outside.has(first)) problems.push(`A table in "${name(box)}" starts its words at ${first}, on no other start line (${[...outside].sort((a, b) => a - b).join(", ")})`);
        }
      }
    }
  };
  nearMisses(texts.filter((t) => !["right", "end", "center"].includes(t.align)), "left", "Left edges");
  nearMisses(texts.filter((t) => ["right", "end"].includes(t.align)), "right", "Right edges");

  // Items side by side in a row share one centre line.
  for (const row of document.querySelectorAll("*")) {
    const s = getComputedStyle(row);
    if (!/flex|grid/.test(s.display) || s.flexDirection.startsWith("column")) continue;
    const kids = [...row.children].filter(visible);
    if (kids.length < 2) continue;
    const centres = kids.map((k) => { const r = k.getBoundingClientRect(); return { k, c: round(r.top + r.height / 2), top: r.top, bottom: r.bottom }; });
    const sameLine = centres.filter((x) => x.top < centres[0].bottom && x.bottom > centres[0].top);
    for (const x of sameLine.slice(1)) {
      const d = Math.abs(x.c - sameLine[0].c);
      if (d >= 1 && d <= NEAR) problems.push(`Off centre by ${d}px in a row: "${name(sameLine[0].k)}" and "${name(x.k)}"`);
    }
  }

  // Values off the system.
  const scale = new Set(["0px", "8px", "16px", "24px", "48px", "normal"]);
  for (const el of document.querySelectorAll("*")) {
    if (!visible(el)) continue;
    const s = getComputedStyle(el);
    for (const p of ["rowGap", "columnGap"]) if (/flex|grid/.test(s.display) && !scale.has(s[p])) problems.push(`Gap ${s[p]} is off the scale on "${name(el)}"`);
  }

  return problems.length ? [...new Set(problems)] : "No near misses found.";
})();

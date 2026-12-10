// Shared behaviour for the livelier prototypes. Plain browser features only (Chrome and Edge 151 or later).
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const isNow = () => document.body.classList.contains("now");
const calm = () => isNow() || matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Swap content with a short cross-fade. Parts that stay (the sidebar, the header) do not move. */
function swap(fn) {
  if (calm() || !document.startViewTransition) return fn();
  document.startViewTransition(fn);
}

/** The prototype's bar: the pages, and a switch between today's look and the proposed one. */
function bar(current, toggle = true) {
  const pages = [["index.html", "Overview"], ["review.html", "Review screen"], ["popups.html", "Pop-ups"], ["lists.html", "Lists and settings"]];
  const el = document.createElement("header");
  el.className = "pbar";
  el.innerHTML = pages.map(([href, name]) => `<a href="${href}"${href === current ? ' aria-current="page"' : ""}>${name}</a>`).join("") +
    `<span class="sp"></span>` +
    (toggle ? `<span class="seg" role="group" aria-label="Look"><button data-look="now">Now</button><button data-look="new">Proposed</button></span>` : "");
  document.body.prepend(el);
  const set = (look) => {
    document.body.classList.toggle("now", look === "now");
    $$("[data-look]", el).forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.look === look)));
    $$(".tabs").forEach(underline);
  };
  $$("[data-look]", el).forEach((b) => b.addEventListener("click", () => set(b.dataset.look)));
  if (toggle) set("new");
}

/** Tabs: the underline slides to the chosen tab, and its content cross-fades. */
function underline(tabs) {
  const on = $("[aria-selected=true]", tabs);
  if (!on) return;
  tabs.style.setProperty("--x", `${on.offsetLeft}px`);
  tabs.style.setProperty("--w", `${on.offsetWidth}px`);
}
function tabs(el, onPick) {
  el.insertAdjacentHTML("beforeend", "<i></i>");
  const pick = (b, quiet) => {
    $$("button", el).forEach((t) => t.setAttribute("aria-selected", String(t === b)));
    underline(el);
    const show = () => { $$(`[data-tab]`, document).filter((p) => p.dataset.set === el.id).forEach((p) => (p.hidden = p.dataset.tab !== b.dataset.for)); onPick?.(b.dataset.for); };
    quiet ? show() : swap(show);
  };
  $$("button", el).forEach((b) => b.addEventListener("click", () => pick(b)));
  pick($("[aria-selected=true]", el) ?? $("button", el), true);
  addEventListener("resize", () => underline(el));
  return (name) => pick($(`[data-for="${name}"]`, el));
}

/** A count that changes is noticed: the new number fades up into place. */
function setCount(el, n) {
  el.textContent = n > 0 ? String(n) : "";
  el.classList.remove("tick");
  void el.offsetWidth;
  el.classList.add("tick");
}

/** A quiet confirmation at the bottom centre, with Undo where the action can be undone. */
let toastTimer;
function toast(words, undo) {
  let el = $("#toast");
  if (!el) { el = document.createElement("div"); el.id = "toast"; el.className = "toast"; el.popover = "manual"; el.setAttribute("role", "status"); document.body.append(el); }
  el.innerHTML = `<span>${words}</span>${undo ? "<button>Undo</button>" : ""}`;
  if (undo) $("button", el).addEventListener("click", () => { undo(); el.hidePopover(); });
  if (el.matches(":popover-open")) el.hidePopover();
  el.showPopover();
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.matches(":popover-open") && el.hidePopover(), 6000);
}

/** A row that leaves closes its space, and its neighbours slide up. Returns a way to bring it back. */
function leave(row) {
  row.classList.add("out");
  row.inert = true;
  return () => { row.classList.remove("out"); row.inert = false; };
}

/** A button that is working keeps its word and its width, and shows a spinner. */
function busy(btn, ms, then) {
  btn.setAttribute("aria-busy", "true");
  const sp = document.createElement("span"); sp.className = "spin";
  const t = setTimeout(() => btn.prepend(sp), 400);
  setTimeout(() => { clearTimeout(t); sp.remove(); btn.removeAttribute("aria-busy"); then(); }, ms);
}

/** A copy button reads "Copied" for a moment, then returns. Its width is kept. */
function copied(btn) {
  const word = btn.textContent; btn.style.width = `${btn.offsetWidth}px`; btn.textContent = "Copied";
  setTimeout(() => { btn.textContent = word; }, 1500);
}

document.addEventListener("click", (e) => {
  const sw = e.target.closest(".sw");
  if (sw) sw.setAttribute("aria-checked", String(sw.getAttribute("aria-checked") !== "true"));
  const close = e.target.closest("[data-close]");
  if (close) close.closest("dialog").close();
  const open = e.target.closest("[data-open]");
  if (open) $(`#${open.dataset.open}`).showModal();
});

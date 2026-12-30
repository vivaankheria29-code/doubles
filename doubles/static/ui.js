// Small helpers shared by the owner's app and the guest page.

export const $ = (sel) => document.querySelector(sel);

/** Build an element. Text always goes in as text, never as HTML. */
export function h(tag, props = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v == null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k in el && k !== "list") el[k] = v;
    else el.setAttribute(k, v);
  }
  el.append(...children.flat().filter((c) => c != null && c !== false));
  return el;
}

export const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;

/** Rows of photos at their own proportions, like prints laid on a table. */
export function photoTable(photos, src, onopen, badge = () => null) {
  return h("div", { className: "table" }, photos.map((p, i) => {
    const ratio = p.width / p.height;
    const tile = h("button", { className: "print", onclick: () => onopen(i), "aria-label": `Open ${p.filename}` },
      h("img", { src: src(p, "thumb"), alt: "", loading: "lazy" }), badge(p));
    tile.style.setProperty("--ratio", ratio);
    return tile;
  }));
}

/** Full-screen photo with arrow-key navigation. `side` adds panel content. */
export function openViewer(photos, index, src, { overlay, side } = {}) {
  const dlg = $("#viewer");
  let i = index;
  const show = () => {
    const p = photos[i];
    const frame = h("div", { className: "frame" }, h("img", { src: src(p, "view"), alt: p.filename }),
      overlay ? overlay(p) : null);
    frame.style.setProperty("--ratio", p.width / p.height);
    dlg.replaceChildren(
      h("div", { className: "viewer-top" },
        h("span", { className: "viewer-name" }, p.filename),
        h("a", { className: "btn quiet", href: src(p, "original"), download: p.filename }, "Download"),
        side ? side(p) : null,
        h("button", { className: "btn quiet", onclick: () => dlg.close() }, "Close")),
      h("div", { className: "stage" },
        h("button", { className: "step", disabled: i === 0, "aria-label": "Previous photo", onclick: () => go(-1) }, "‹"),
        frame,
        h("button", { className: "step", disabled: i === photos.length - 1, "aria-label": "Next photo", onclick: () => go(1) }, "›")));
  };
  const go = (d) => { if (photos[i + d]) { i += d; show(); } };
  dlg.onkeydown = (e) => {
    if (e.key === "ArrowLeft") go(-1);
    if (e.key === "ArrowRight") go(1);
  };
  dlg.onclick = (e) => { if (e.target.classList.contains("stage")) dlg.close(); };
  show();
  if (!dlg.open) dlg.showModal();
  return { photo: () => photos[i], replace: (list) => {
    const at = list.findIndex((p) => p.id === photos[i].id);
    if (at < 0) return dlg.close();
    photos = list; i = at; show();
  } };
}

/** Everyone's envelopes, with people seen only once kept apart. */
export function envelopeWall(people, photosOf, src, faceImg, unnamed) {
  const envelope = (p) => h("a", { className: "envelope", href: `#/person/${p.id}` },
    h("div", { className: "peek" }, photosOf(p).slice(0, 3).map((x) => h("img", { src: src(x, "thumb"), alt: "", loading: "lazy" }))),
    h("div", { className: "pocket" },
      h("div", { className: "window" }, faceImg(p.cover)),
      h("div", { className: "label" },
        h("span", { className: p.name || !unnamed ? "who" : "who unnamed" }, p.name || unnamed || p.label),
        h("span", { className: "count" }, plural(p.photo_ids.length, "photo")))));
  const several = people.filter((p) => p.photo_ids.length > 1);
  const once = people.filter((p) => p.photo_ids.length === 1);
  return h("div", {},
    h("h1", {}, unnamed ? plural(people.length, "person", "people") : "Find yourself"),
    h("div", { className: "envelopes" }, (several.length ? several : once).map(envelope)),
    several.length && once.length ? [h("h2", { className: "section" }, "Seen in one photo"),
      h("div", { className: "envelopes small" }, once.map(envelope))] : null);
}

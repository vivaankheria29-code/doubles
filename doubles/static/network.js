// What anyone on the network sees: browse and download, nothing else.
import { $, h, plural, photoTable, openViewer, envelopeWall } from "./ui.js";

let data = { people: [], photos: [] };
let problem = null;
let snapshot = "";

const src = (p, size) => `/w/photos/${p.id}/${size}`;
const faceImg = (id) => h("img", { src: `/w/faces/${id}.jpg`, alt: "", loading: "lazy" });
const photosOf = (p) => { const ids = new Set(p.photo_ids); return data.photos.filter((x) => ids.has(x.id)); };
const table = (photos) => photoTable(photos, src, (i) => openViewer(photos, i, src));
const message = (title, text) => h("section", { className: "empty" }, h("h1", {}, title), h("p", {}, text));

function view() {
  if (problem) return message(...problem);
  if (!data.photos.length) return message("No photos yet", "They show up here as soon as they're added.");
  const id = location.hash.match(/^#\/person\/(\d+)$/)?.[1];
  const p = data.people.find((x) => x.id === +id);
  if (id && !p) return message("This envelope is gone", "Go back to People to find yourself again.");
  if (p) {
    const photos = photosOf(p);
    return h("div", {}, h("div", { className: "sleeve" },
      h("div", { className: "window" }, faceImg(p.cover)),
      h("div", { className: "sleeve-name" }, h("h1", {}, p.label), h("p", {}, plural(photos.length, "photo"))),
      h("a", { className: "btn", href: `/w/people/${p.id}/zip`, download: "" }, "Download all")), table(photos));
  }
  if (location.hash === "#/photos" || !data.people.length)
    return h("div", {}, h("h1", {}, plural(data.photos.length, "photo")), table(data.photos));
  return envelopeWall(data.people, photosOf, src, faceImg);
}

function render() {
  $("#main").replaceChildren(view());
  for (const a of document.querySelectorAll("[data-tab]"))
    a.toggleAttribute("aria-current", (a.dataset.tab === "photos") === (location.hash === "#/photos"));
  $("#all").hidden = !!problem || !data.people.length;
}

async function refresh() {
  try {
    const res = await fetch("/w/data");
    // Full access was turned back on, so /w/ no longer applies.
    if (res.ok && res.headers.get("X-Doubles-Mode") === "full") return location.replace("/");
    if (res.ok) { data = await res.json(); problem = null; }
    else problem = ["Photos aren't being shared right now", "Ask the person running Doubles to turn Wi-Fi sharing on."];
  } catch {
    problem = ["Can't reach the photos", "Check that you're on the same Wi-Fi and that Doubles is still running."];
  }
  const next = JSON.stringify([data, problem]);
  if (next !== snapshot) { snapshot = next; render(); }
}

addEventListener("hashchange", () => { render(); scrollTo(0, 0); });
// Pick up new photos and names while the page is open.
setInterval(() => { if (!document.hidden) refresh(); }, 10000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
refresh();

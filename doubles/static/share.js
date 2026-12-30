import { $, h, plural, photoTable, openViewer } from "./ui.js";

const base = location.pathname.replace(/\/$/, "");
const src = (p, size) => `${base}/${p.id}/${size}`;

const res = await fetch(`${base}/data`).catch(() => null);
if (!res?.ok) {
  $("#main").append(h("section", { className: "empty" },
    h("h1", {}, res ? "This link has been turned off" : "Can't reach the photos"),
    h("p", {}, res ? "Ask the person who sent it for a new one."
      : "Check that you're on the same Wi-Fi as the person who sent the link, then reload.")));
} else {
  const { name, photos } = await res.json();
  document.title = name ? `Photos of ${name}` : "Your photos";
  $("#main").append(
    h("div", { className: "sleeve guest" },
      h("div", {},
        h("h1", {}, name ? `Photos of ${name}` : "Your photos"),
        h("p", {}, plural(photos.length, "photo"))),
      h("a", { className: "btn", href: `${base}/zip`, download: "" }, "Download all")),
    photoTable(photos, src, (i) => openViewer(photos, i, src)));
}

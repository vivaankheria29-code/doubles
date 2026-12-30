import { $, h, plural, photoTable, openViewer, envelopeWall } from "./ui.js";

let state = { people: [], photos: [], pending: 0, error: null, lan: false };
let snapshot = "";
let loaded = false;
let upload = null; // { done, total } while files are being sent
let viewer = null;

const main = $("#main"), dialog = $("#dialog");
const src = (p, size) => `/api/photos/${p.id}/${size}`;
const faceImg = (id, alt = "") => h("img", { src: `/api/faces/${id}.jpg`, alt, loading: "lazy" });
const person = (id) => state.people.find((p) => p.id === id);
const photosOf = (p) => { const ids = new Set(p.photo_ids); return state.photos.filter((x) => ids.has(x.id)); };

async function api(method, path, body) {
  let res;
  try {
    res = await fetch(path, { method, body: body && JSON.stringify(body),
      headers: body ? { "Content-Type": "application/json" } : {} });
  } catch { throw new Error("Doubles isn't responding. Check that it's still running."); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(typeof data.detail === "string" ? data.detail : "That didn't work. Try again."), { status: res.status });
  return data;
}

let toastTimer;
function toast(text) {
  const t = $("#toast");
  t.textContent = text;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, 5000);
}

/** Run a change, then refresh. Returns undefined if it failed. */
async function change(fn, done) {
  try {
    const out = await fn();
    await refresh();
    if (done) toast(done);
    return out;
  } catch (e) { toast(e.message); await refresh().catch(() => {}); }
}

let timer;
const poll = () => (document.hidden && !upload ? null : refresh().catch(() => {}));
document.addEventListener("visibilitychange", () => { if (!document.hidden) poll(); });

async function refresh() {
  clearTimeout(timer);
  try {
    const next = await api("GET", "/api/state");
    const text = JSON.stringify(next);
    if (text !== snapshot || !loaded) {
      state = next; loaded = true;
      // Don't pull a name field out from under someone who is typing in it.
      // The snapshot stays old, so the next refresh draws what was skipped.
      if (document.activeElement?.id !== "name") { snapshot = text; render(); }
      if (viewer && $("#viewer").open) viewer.replace(viewer.list());
    }
  } catch (e) {
    // Access was changed on the computer running Doubles: load what's allowed now.
    if (e.status === 403) location.replace("/w/");
    throw e;
  } finally {
    renderStatus();
    // Other people may be using the app too, so keep up with their changes.
    timer = setTimeout(poll, state.pending || upload ? 1200 : 5000);
  }
}

// ---- adding photos ------------------------------------------------------

const looksLikePhoto = (f) => f.type.startsWith("image/") || /\.(jpe?g|png|webp|hei[cf]|tiff?|bmp)$/i.test(f.name);

async function addFiles(list) {
  const files = [...list].filter(looksLikePhoto);
  if (!files.length) return toast("No photos found in that selection");
  if (upload) { upload.total += files.length; upload.queue.push(...files); return; }
  upload = { done: 0, total: files.length, queue: files, repeats: 0, failed: [] };
  refresh().catch(() => {});
  const worker = async () => {
    for (let f; (f = upload.queue.shift());) {
      const form = new FormData();
      form.append("file", f);
      try {
        const res = await fetch("/api/photos", { method: "POST", body: form });
        if (!res.ok) upload.failed.push(f.name);
        else if (!(await res.json()).new) upload.repeats++;
      } catch { upload.failed.push(f.name); }
      upload.done++;
      renderStatus();
    }
  };
  await Promise.all([worker(), worker(), worker()]);
  const { failed, repeats } = upload;
  upload = null;
  if (failed.length) toast(`Couldn't add ${failed.slice(0, 3).join(", ")}${failed.length > 3 ? ` and ${failed.length - 3} more` : ""}`);
  else if (repeats) toast(`${plural(repeats, "photo was", "photos were")} already here`);
  refresh().catch((e) => toast(e.message));
}

function chooseSource() {
  dialog.replaceChildren(
    h("h2", {}, "Add photos"),
    h("div", { className: "stack" },
      h("button", { className: "btn", onclick: () => { dialog.close(); $("#files").click(); } }, "Choose photos"),
      h("button", { className: "btn quiet", onclick: () => { dialog.close(); $("#folder").click(); } }, "Choose a folder"),
      h("button", { className: "btn quiet", onclick: () => dialog.close() }, "Cancel")),
    h("p", { className: "note" }, "You can also drag photos onto this page. They're copied to the computer running Doubles; your originals stay where they are."));
  dialog.showModal();
}

/** Files from a drop, including everything inside dropped folders. */
async function droppedFiles(items) {
  const out = [];
  const walk = async (entry) => {
    if (entry.isFile) out.push(await new Promise((ok, no) => entry.file(ok, no)));
    else {
      const reader = entry.createReader();
      for (let batch; (batch = await new Promise((ok, no) => reader.readEntries(ok, no))).length;)
        for (const e of batch) await walk(e);
    }
  };
  const entries = [...items].map((i) => i.webkitGetAsEntry?.()).filter(Boolean);
  for (const e of entries) await walk(e);
  return out;
}

// ---- views --------------------------------------------------------------

function renderStatus() {
  const el = $("#status");
  let content = null;
  if (state.error) {
    content = [h("strong", {}, "Can't sort yet. "),
      "Doubles needs to download its face models once, and couldn't. Check your internet connection. ",
      h("button", { className: "link", onclick: () => api("POST", "/api/retry").then(() => setTimeout(refresh, 1500)).catch((e) => toast(e.message)) }, "Try again")];
  } else if (upload) content = [`Adding photos: ${upload.done} of ${upload.total}`];
  else if (state.pending) content = [`Looking for faces: ${plural(state.pending, "photo")} to go`];
  el.hidden = !content;
  el.classList.toggle("bad", !!state.error);
  if (content) el.replaceChildren(...content);
}

function peopleView() {
  if (!state.photos.length) {
    return h("section", { className: "empty" },
      h("div", { className: "envelope blank", "aria-hidden": "true" },
        h("div", { className: "peek" }, h("i"), h("i"), h("i")), h("div", { className: "pocket" })),
      h("h1", {}, "Everyone gets their photos"),
      h("p", {}, "Add the photos from a trip, a party or a wedding. Doubles finds each person and fills an envelope with every photo they're in, ready to hand out."),
      h("button", { className: "btn", onclick: chooseSource }, "Add photos"),
      h("p", { className: "note" }, state.network === "off"
        ? "Your photos stay on this computer."
        : "Photos are kept on the computer running Doubles, and anyone on the same Wi-Fi can open them."));
  }
  if (!state.people.length) {
    return h("section", { className: "empty" },
      h("h1", {}, state.pending ? "Sorting your photos" : "No faces found"),
      h("p", {}, state.pending ? "Envelopes appear here as soon as the photos have been looked through."
        : "Try photos where faces are larger and facing the camera."));
  }
  return envelopeWall(state.people, photosOf, src, faceImg, "Add a name");
}

function photosView() {
  if (!state.photos.length) return peopleView();
  const names = (p) => {
    if (p.status === "pending") return "Waiting";
    if (p.status === "failed") return "Couldn't scan";
    return p.faces.some((f) => f.person_id != null) ? null : "No one";
  };
  return h("div", {},
    h("h1", {}, plural(state.photos.length, "photo")),
    photoTable(state.photos, src, (i) => view(() => state.photos, i),
      (p) => names(p) && h("span", { className: "tag" }, names(p))));
}

function personView(id) {
  const p = person(id);
  if (!p) return h("section", { className: "empty" }, h("h1", {}, "This envelope is gone"),
    h("p", {}, "It may have been merged with someone else."), h("a", { className: "btn", href: "#/" }, "See everyone"));
  const photos = photosOf(p);
  const save = async (e) => {
    const value = e.target.value.trim();
    if (value !== p.name) await change(() => api("PATCH", `/api/people/${id}`, { name: value }));
  };
  const nameField = h("input", { id: "name", value: p.name, placeholder: "Add a name", maxLength: 80,
    autocomplete: "off", "aria-label": "Name",
    onkeydown: (e) => { if (e.key === "Enter") e.target.blur(); }, onblur: save });
  return h("div", {},
    h("div", { className: "sleeve" },
      h("div", { className: "window" }, faceImg(p.cover)),
      h("div", { className: "sleeve-name" }, nameField, h("p", {}, plural(photos.length, "photo"))),
      h("div", { className: "sleeve-actions" },
        h("button", { className: "btn", onclick: () => shareDialog(id) }, p.share_url ? "Show link" : "Share"),
        h("a", { className: "btn quiet", href: `/api/people/${id}/zip`, download: "" }, "Download"),
        state.people.length > 1 && h("button", { className: "btn quiet", onclick: async () => {
          const other = await pickPerson("Who is this the same as?", [id]);
          if (other == null) return;
          const out = await change(() => api("POST", `/api/people/${id}/merge`, { into: other }), "Merged");
          if (out) location.hash = `#/person/${out.id}`;
        } }, "Merge"),
        h("button", { className: "btn quiet", onclick: async () => {
          if (!await confirmBox("Hide this person?", "Their envelope goes away and new photos start a fresh one. The photos themselves stay.", "Hide")) return;
          if (await change(() => api("POST", `/api/people/${id}/ignore`), "Hidden")) location.hash = "#/";
        } }, "Hide"))),
    h("p", { className: "note" }, "See someone who doesn't belong? Open the photo and select their face."),
    photoTable(photos, src, (i) => view(() => (person(id) ? photosOf(person(id)) : []), i)));
}

function view(list, index) {
  viewer = openViewer(list(), index, src, {
    overlay: (p) => p.faces.map((f) => {
      const who = f.person_id == null ? null : person(f.person_id);
      const label = who ? who.label : "Hidden";
      const box = h("button", { className: f.ignored ? "face hidden-face" : "face", onclick: () => faceDialog(f),
        "aria-label": `${label}. Change who this is` }, h("span", {}, label));
      const [x, y, w, ht] = f.box;
      Object.assign(box.style, { left: `${x * 100}%`, top: `${y * 100}%`, width: `${w * 100}%`, height: `${ht * 100}%` });
      return box;
    }),
    side: (p) => h("button", { className: "btn quiet", onclick: async () => {
      if (await confirmBox("Delete this photo?", "It's removed from Doubles and from everyone's envelope. The file you added it from isn't touched.", "Delete"))
        change(() => api("DELETE", `/api/photos/${p.id}`), "Deleted");
    } }, "Delete"),
  });
  viewer.list = list;
}

// ---- dialogs ------------------------------------------------------------

/** Show the dialog and resolve with what was picked, or null if dismissed. */
function ask(build) {
  return new Promise((resolve) => {
    let answer = null;
    const pick = (v) => { answer = v; dialog.close(); };
    dialog.replaceChildren(...build(pick));
    dialog.addEventListener("close", () => resolve(answer), { once: true });
    dialog.showModal();
  });
}

const confirmBox = (title, text, action) => ask((pick) => [
  h("h2", {}, title), h("p", {}, text),
  h("div", { className: "row" }, h("button", { className: "btn danger", onclick: () => pick(true) }, action),
    h("button", { className: "btn quiet", onclick: () => pick(null) }, "Cancel"))]);

const faceGrid = (people, pick) => h("div", { className: "faces" }, people.map((p) =>
  h("button", { onclick: () => pick(p.id) }, faceImg(p.cover), h("span", {}, p.label))));

const pickPerson = (title, except) => ask((pick) => [
  h("h2", {}, title), faceGrid(state.people.filter((p) => !except.includes(p.id)), pick),
  h("div", { className: "row" }, h("button", { className: "btn quiet", onclick: () => pick(null) }, "Cancel"))]);

async function faceDialog(face) {
  const others = state.people.filter((p) => p.id !== face.person_id);
  const choice = await ask((pick) => [
    h("div", { className: "face-head" }, faceImg(face.id), h("h2", {}, "Who is this?")),
    others.length ? faceGrid(others, pick) : null,
    h("div", { className: "row" },
      h("button", { className: "btn", onclick: () => pick("new") }, "Someone new"),
      !face.ignored && h("button", { className: "btn quiet", onclick: () => pick("hide") }, "Hide this face"),
      h("button", { className: "btn quiet", onclick: () => pick(null) }, "Cancel")),
  ].filter(Boolean));
  if (choice == null) return;
  if (choice === "hide") change(() => api("POST", `/api/faces/${face.id}/ignore`), "Hidden");
  else change(() => api("POST", `/api/faces/${face.id}/move`, { person_id: choice === "new" ? null : choice }), "Moved");
}

async function shareDialog(id) {
  const out = await change(() => api("POST", `/api/people/${id}/share`));
  if (!out) return;
  const p = person(id);
  const field = h("input", { value: out.share_url, readOnly: true, "aria-label": "Link", onfocus: (e) => e.target.select() });
  const copy = async (e) => {
    try { await navigator.clipboard.writeText(out.share_url); e.target.textContent = "Copied"; }
    catch {
      // Browsers only offer the clipboard API on localhost or HTTPS.
      field.select();
      if (document.execCommand("copy")) e.target.textContent = "Copied";
      else toast("Select the link and copy it");
    }
  };
  const off = await ask((pick) => [
    h("h2", {}, `Share with ${p.label}`),
    h("img", { className: "qr", src: `/api/people/${id}/qr.svg`, alt: "QR code for the link" }),
    h("div", { className: "row tight" }, field, h("button", { className: "btn", onclick: copy }, "Copy")),
    h("p", { className: "note" }, state.lan
      ? "Works for anyone on your Wi-Fi while Doubles is running. They see only the photos this person is in, including new ones."
      : "This link only opens on this computer. To share over Wi-Fi, restart Doubles without --private, or send the download instead."),
    h("div", { className: "row" }, h("button", { className: "btn quiet", onclick: () => pick(null) }, "Done"),
      h("button", { className: "btn quiet", onclick: () => pick("off") }, "Turn off link"))]);
  if (off) change(() => api("DELETE", `/api/people/${id}/share`), "Link turned off");
}

const MODES = [
  ["full", "Use the whole app", "Add, name, move, delete and download photos, the same as here."],
  ["view", "View and download only", "Find themselves and download. They can't change anything."],
  ["off", "Nothing", "Only this computer can use Doubles. Links you made with Share still open."],
];

function networkDialog() {
  const on = state.network !== "off";
  const choose = async (mode) => {
    await change(() => api("PUT", "/api/network", { mode }));
    networkDialog();
  };
  dialog.replaceChildren(...[
    h("h2", {}, on ? "Open Doubles on another device" : "Other devices can't connect"),
    on && h("img", { className: "qr", src: "/api/network/qr.svg", alt: "QR code for the address" }),
    on && h("p", { className: "address" }, state.network_url),
    on && h("p", { className: "note" }, "On the same Wi-Fi, scan the code or type the address into any browser."),
    state.host && h("fieldset", { className: "modes" },
      h("legend", {}, "People on your Wi-Fi can"),
      MODES.map(([mode, title, text]) => h("label", {},
        h("input", { type: "radio", name: "mode", checked: state.network === mode, onchange: () => choose(mode) }),
        h("span", {}, h("strong", {}, title), h("span", { className: "note" }, text))))),
    h("div", { className: "row" }, h("button", { className: "btn", onclick: () => dialog.close() }, "Done")),
  ].filter(Boolean));
  if (!dialog.open) dialog.showModal();
}

// ---- start --------------------------------------------------------------

function render() {
  if (!loaded) return;
  const m = location.hash.match(/^#\/person\/(\d+)$/);
  const photos = location.hash === "#/photos";
  main.replaceChildren(m ? personView(+m[1]) : photos ? photosView() : peopleView());
  for (const a of document.querySelectorAll("[data-tab]"))
    a.toggleAttribute("aria-current", (a.dataset.tab === "photos") === photos);
  $("#export").hidden = !state.people.length;
  $("#network").hidden = !state.lan;
  $("#network").textContent = state.network === "off" ? "Wi-Fi: off" : "Wi-Fi: on";
}

addEventListener("hashchange", () => { render(); scrollTo(0, 0); });
$("#add").onclick = chooseSource;
$("#network").onclick = networkDialog;
for (const id of ["#files", "#folder"])
  $(id).onchange = (e) => { addFiles(e.target.files); e.target.value = ""; };

const drop = $("#drop");
const hasFiles = (e) => e.dataTransfer?.types.includes("Files");
addEventListener("dragover", (e) => { if (hasFiles(e)) { e.preventDefault(); drop.hidden = false; } });
addEventListener("dragleave", (e) => { if (!e.relatedTarget) drop.hidden = true; });
addEventListener("drop", async (e) => {
  if (!hasFiles(e)) return;
  e.preventDefault();
  drop.hidden = true;
  try { addFiles(await droppedFiles(e.dataTransfer.items)); } catch { toast("Couldn't read what was dropped"); }
});

refresh().catch((e) => toast(e.message));

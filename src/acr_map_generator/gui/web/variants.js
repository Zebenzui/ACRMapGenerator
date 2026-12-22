"use strict";
// --- 1 · Route, under the stage chosen in the Stages list: its other ways to drive it ([[variants]]), beside it in the game's
// menu: a shorter one, the other direction, or both. The one clicked is on the map, its start and finish to drag along the road. ---
const VARIANT_COLOR = "#1a73e8";
const ROOM_COLOR = "#2e9d4f"; // where a point dragged may go
const variants = { of: null, list: [], most: 0, file: false, full_m: 0, fullTurned: [], open: null, naming: false, box: el("ul", { className: "variants" }) };

variants.load = async function (o) {
  if (variants.of !== o) {
    variants.open = null;
    variants.of = o; // (Full stage's list: this stage's placemarks)
    variants.show(null); // not the stage before's meanwhile
  }
  variants.of = o;
  variants.place();
  let r = null;
  try {
    r = await api("variants", o.label);
  } catch (e) {
    reportError(e.message);
  }
  if (state.stage === o) variants.show(r);
};

variants.show = function (r) {
  const { variants: list = [], most = 0, file = false, full_m = 0, full_turned_splits: fullTurned = [] } = r || {};
  Object.assign(variants, { list, most, file, full_m, fullTurned });
  variants.redraw();
};
variants.redraw = function () {
  variants.rows();
  variants.draw();
  drawStageMarks(); // the full stage's start, finish and splits, or none with a variant open
  if (typeof redrawProfile === "function") redrawProfile(); // its road only, the way it is driven
};
// the elevation profile's part for the variant open: its start to its finish along the line built (line: m, lat, lon),
// driven backwards when reversed, with its start, splits and finish: {a, b, back, marks: [[m, class, label]]}, or null
variants.profilePart = function (line) {
  const v = variants.shown();
  if (!v || !v.points.start || !v.points.finish) return null;
  // the nearest point of the line (within: which of its metres may be), or of all of it when none is
  const mAt = ([lon, lat], within = () => true) => {
    const c = Math.cos((lat * Math.PI) / 180);
    let best = -1,
      least = Infinity;
    for (let i = 0; i < line.m.length; i++) {
      if (!within(line.m[i])) continue;
      const d = ((line.lon[i] - lon) * c) ** 2 + (line.lat[i] - lat) ** 2;
      if (d < least) [best, least] = [i, d];
    }
    return best < 0 ? mAt([lon, lat]) : line.m[best];
  };
  const s = mAt(v.points.start);
  // its finish about its length on from its start, the way it is driven: a road that passes near itself has another
  // point as near
  const near = (m) => (v.reverse ? s - m : m - s) > 0.6 * v.length_m && (v.reverse ? s - m : m - s) < 1.4 * v.length_m;
  const f = mAt(v.points.finish, near);
  const [lo, hi] = [Math.min(s, f), Math.max(s, f)];
  const marks = [[s, "start", "S"]];
  for (const [n, p] of Object.entries(v.points)) if (n.startsWith("split")) marks.push([mAt(p, (m) => m > lo && m < hi), "split", n.slice(6)]);
  marks.push([f, "finish", "F"]);
  return { a: Math.min(s, f), b: Math.max(s, f), back: v.reverse, marks };
};
// the variant open in Route, on the stage shown, or null: its start, finish and splits are the map's then (#529)
variants.shown = function () {
  if (state.stepNo !== STEP.route || !state.stage || state.stage !== variants.of) return null;
  return variants.list.find((v) => v.name === variants.open) || null;
};
// a start, finish, stop or split put by a click on the road (E) with a variant open: that variant's. A split goes in
// the order the variant is driven
variants.setPoint = function (word, at) {
  const v = variants.shown();
  if (!v) return;
  const i = variants.list.indexOf(v);
  const km = (q) => variants.onLine(q[1], q[0]).km;
  if (word !== "split") {
    // as far as a drag may take it (its limits), on the road
    const on = v.limits[word] ? variants.onLine(at.lat, at.lng, v.limits[word]) : { lon: at.lng, lat: at.lat };
    return variants.edit((vs) => (vs[i][word] = { lon: on.lon, lat: on.lat }));
  }
  const [lo, hi] = [km(v.points.start), km(v.points.finish)].sort((a, b) => a - b);
  const k = km([at.lng, at.lat]);
  if (!(lo < k && k < hi)) return setStatus(t("route.variants.outside", { name: v.title }));
  const p = { lon: at.lng, lat: at.lat };
  const along = (q) => variants.onLine(q.lat, q.lon).km * (v.reverse ? -1 : 1);
  variants.edit((vs) => (vs[i].splits = [...vs[i].splits, p].sort((a, b) => along(a) - along(b))));
};

// as the stage file has it: the points it gives itself (the others follow the full stage's), its calls changed by
// hand and its own rally day items (3 · Props), for a removed one to come back with them (Ctrl+Z)
variants.raw = function (v) {
  const p = (n) => (v.given.includes(n) ? { lon: v.points[n][0], lat: v.points[n][1] } : null);
  const splits = v.given.filter((n) => n.startsWith("split")).map(p);
  return { name: v.name, label: v.label, reverse: v.reverse, start: p("start"), splits, finish: p("finish"), stop: p("stop"), pacenotes: v.pacenotes, rally: v.rally };
};

// change(list): the whole list as raw() gives it, changed in place
variants.edit = async function (change) {
  const o = state.stage;
  const before = variants.list.map(variants.raw);
  const list = JSON.parse(JSON.stringify(before));
  change(list);
  if (await variants.commit(o, list)) pushUndo(o, { variants: before });
};
variants.commit = async function (o, list) {
  let r;
  try {
    r = await api("set_variants", o.label, list);
  } catch (e) {
    reportError(e.message);
    if (state.stage === o) variants.redraw(); // a point dragged goes back
    return false;
  }
  terrain.markUnsaved(o); // kept in the same draft as Terrain's edits until Save
  rally.forget(o, (r.variants || []).map((v) => v.name)); // 3 · Props' undos of one removed
  if (state.stage === o) variants.show(r);
  return true;
};

// v: the new one as raw() gives it, without a name (core.variants.set_text gives it one); it is then the one shown
variants.add = async function (v) {
  const had = new Set(variants.list.map((x) => x.name));
  await variants.edit((vs) => vs.push(v));
  const added = variants.list.find((x) => !had.has(x.name));
  if (added) variants.pick(added.name);
};
// the stage's line as drawn: the nearest point on it (between two parts of it, 0 to 1), and its km along the line
variants.onLine = function (lat, lon, [from, to] = [0, 1]) {
  const { trace } = state.stage;
  const cum = kmAlong(trace);
  const [a, b] = [from * cum.at(-1), to * cum.at(-1)];
  const cos = Math.cos((lat * Math.PI) / 180);
  let best = { d: Infinity };
  for (let i = 1; i < trace.length; i++) {
    const long = cum[i] - cum[i - 1];
    if (!long || cum[i] < a || cum[i - 1] > b) continue;
    const [ax, ay, bx, by] = [(trace[i - 1][0] - lon) * cos, trace[i - 1][1] - lat, (trace[i][0] - lon) * cos, trace[i][1] - lat];
    const [dx, dy] = [bx - ax, by - ay];
    const [u0, u1] = [Math.max(0, (a - cum[i - 1]) / long), Math.min(1, (b - cum[i - 1]) / long)];
    const u = Math.max(u0, Math.min(u1, -(ax * dx + ay * dy) / (dx * dx + dy * dy || 1)));
    const d = Math.hypot(ax + u * dx, ay + u * dy);
    if (d < best.d) best = { d, km: cum[i - 1] + u * (cum[i] - cum[i - 1]), lon: lon + (ax + u * dx) / cos, lat: lat + ay + u * dy };
  }
  return best;
};
// where a new shorter one starts: the middle half of the stage, to drag from there
variants.middle = function () {
  const { trace, marks } = state.stage;
  const mark = (timing, none) => {
    const m = marks.find((x) => x.timing === timing);
    return m ? variants.onLine(m.lat, m.lon).km : none;
  };
  const a = mark("start", 0),
    b = mark("finish", kmAlong(trace).at(-1));
  const at = (k) => {
    const [lon, lat] = pointAtKm(trace, k);
    return { lon, lat };
  };
  return { start: at(a + (b - a) / 4), finish: at(b - (b - a) / 4) };
};

// name: null for the full stage
variants.pick = function (name) {
  variants.open = name;
  variants.naming = false;
  variants.redraw();
};

// the list under its stage in the tree, whatever draws the tree again; in Route only
variants.place = function () {
  const o = state.stage;
  const li = state.stepNo === STEP.route && o && variants.of === o && $("tree").querySelector(`li[data-label="${CSS.escape(o.label)}"]`);
  if (!li) variants.box.remove();
  else if (variants.box.parentNode !== li) li.firstChild.after(variants.box);
};

variants.rows = function () {
  const full = variants.list.length >= variants.most;
  const why = (none) => (!variants.file ? t("route.variants.noFile") : full ? t("route.variants.most", { most: variants.most }) : none);
  const row = (way, name, m, title, onclick) =>
    el("div", { className: "node", title, onclick }, el("span", { className: "heads", textContent: way }), name, el("span", { className: "info", textContent: m ? km(m / 1000) : "" }));
  const button = (text, title, disabled, onclick) => el("button", { textContent: text, title, disabled, onclick });
  const named = (text) => el("span", { className: "name", textContent: text });
  variants.box.replaceChildren(
    el(
      "li",
      { className: variants.open === null ? "on" : "" },
      row("→", named(t("route.variants.full")), variants.full_m, t("route.variants.full.title"), () => variants.pick(null)),
      variants.open === null ? variants.fullList() : ""
    ),
    ...variants.list.map((v, i) => {
      const open = v.name === variants.open;
      const naming = open && variants.naming;
      const li = el("li", { className: open ? "on" : "" }, row(v.reverse ? "←" : "→", naming ? variants.nameInput(v, i) : named(v.title), v.length_m, t("route.variants.pick"), () => open || variants.pick(v.name)));
      if (open && !naming) li.append(variants.pointsList(v));
      if (v.error) li.append(el("div", { className: "error", textContent: v.error }));
      if (naming) li.append(el("div", { className: "muted", textContent: t("route.variants.rename.hint") }));
      else if (open)
        li.append(
          el(
            "div",
            { className: "todo" },
            button(
              t("route.variants.addTurned"),
              v.has_turned ? t("route.variants.addTurned.has") : why(t("route.variants.addTurned.title")),
              v.has_turned || full,
              () => variants.add({ ...v.turned, reverse: !v.reverse, turned_of: v.name })
            ),
            button(t("route.variants.rename"), t("route.variants.rename.title"), false, () => {
              variants.naming = true;
              variants.rows();
              const input = variants.box.querySelector("input");
              input.focus();
              input.select();
            }),
            button(t("route.variants.remove"), t("route.variants.remove.title"), false, () => variants.edit((vs) => vs.splice(i, 1)))
          ),
          el("div", { className: "muted", textContent: t("route.variants.hint") })
        );
      return li;
    }),
    el(
      "li",
      { className: "todo add" },
      button(t("route.variants.addShort"), why(t("route.variants.addShort.title")), !variants.file || full, () => variants.add(variants.middle())),
      button(t("route.variants.addReverse"), why(t("route.variants.addReverse.title")), !variants.file || full, () => variants.add({ reverse: true, splits: variants.fullTurned }))
    )
  );
};
// under the row open: what belongs to it, its start, finish, stop and splits. The full stage's are the stage's placemarks;
// a variant's are its own, or the full stage's it takes (faded: dragged, one is its own)
const pointNode = (m, n, text, { faded = false, title = "", at } = {}) => {
  const node = el("div", { className: `node${faded ? " inherited" : ""}`, title }, treeBadge(m, n), el("span", { className: "name", textContent: text }));
  node.onclick = (e) => {
    e.stopPropagation();
    map.setView([at[1], at[0]], Math.max(map.getZoom(), 16));
  };
  return el("li", {}, node);
};
variants.fullList = function () {
  const o = variants.of;
  if (!o) return "";
  const nums = splitNumbers(o.marks);
  const kids = o.marks.flatMap((m, i) => (m.timing ? [pointNode(m, nums[i], m.name, { title: markTitle(m), at: [m.lon, m.lat] })] : []));
  return el("ul", { className: "vpoints" }, ...kids);
};
variants.pointsList = function (v) {
  const kids = Object.entries(v.points).map(([n, at]) => {
    const split = n.startsWith("split") ? Number(n.slice(6)) : null;
    const faded = !v.given.includes(n);
    return pointNode({ timing: split ? "split" : n }, split, n, { faded, title: faded ? t("route.variants.inherited") : "", at });
  });
  const splits = Object.keys(v.points).filter((n) => n.startsWith("split")).length;
  if (splits < 2) kids.push(el("li", { className: "muted", textContent: t(splits ? "route.variants.oneSplit" : "route.variants.noSplits") }));
  return el("ul", { className: "vpoints" }, ...kids);
};

// its name in the menu, changed in its row: Enter or a click elsewhere keeps it, Esc does not; empty: the one it has by itself
variants.nameInput = function (v, i) {
  const input = el("input", { value: v.label || v.title, autocomplete: "off" });
  let done = false;
  const finish = async (keep) => {
    if (done) return;
    done = true;
    variants.naming = false;
    const label = input.value.trim();
    if (keep && label !== (v.label || v.title)) await variants.edit((vs) => (vs[i].label = label));
    else variants.rows();
  };
  input.onkeydown = (e) => {
    e.stopPropagation(); // not the map's keys
    if (e.key === "Enter") finish(true);
    if (e.key === "Escape") finish(false);
  };
  input.onblur = () => finish(true);
  return input;
};

variants.draw = function () {
  layers.variant.clearLayers();
  const i = variants.list.findIndex((v) => v.name === variants.open);
  const v = variants.list[i];
  if (!v || !state.stage || state.stage !== variants.of) return;
  const line = v.line.map(ll);
  // the rest of the stage's road faded (#529)
  L.polyline(state.stage.trace.map(ll), { color: "#fff", weight: 12, opacity: 0.55, interactive: false, pane: "lineEdit" }).addTo(layers.variant);
  L.polyline(line, { color: "#fff", weight: 8, opacity: 0.9, interactive: false, pane: "lineEdit" }).addTo(layers.variant);
  L.polyline(line, { color: VARIANT_COLOR, weight: 5, interactive: false, pane: "lineEdit" }).addTo(layers.variant);
  for (const [n, [lon, lat]] of Object.entries(v.points)) {
    const split = n.startsWith("split") ? Number(n.slice(6)) : null;
    const timing = split ? "split" : n;
    const own = v.given.includes(n);
    const tip = [t("route.variants.drag"), own ? t(split ? "route.variants.removeSplit" : "route.variants.backToFull") : t("route.variants.inherited")].join(" · ");
    const mk = mapBadge({ timing, lon, lat }, split, { draggable: true, title: `${v.title}: ${n}<br><span class="muted">${tip}</span>` });
    // right-click: a split of its own goes, a start, finish or stop of its own is the full stage's again
    if (own)
      mk.on("contextmenu", (e) => {
        L.DomEvent.preventDefault(e.originalEvent);
        variants.edit((vs) => (split ? vs[i].splits.splice(split - 1, 1) : (vs[i][n] = null)));
      });
    mk.setZIndexOffset(2000); // over the full stage's own badges
    // it stays on the road, where the build can have it: that stretch is shown while it is dragged
    let on = { lon, lat };
    let room = null;
    mk.on("dragstart", () => {
      const [from, to] = v.limits[n].map((part) => part * kmAlong(state.stage.trace).at(-1));
      room = L.polyline(lineBetween(state.stage.trace, from, to), { color: ROOM_COLOR, weight: 14, opacity: 0.45, interactive: false, pane: "lineEdit" }).addTo(layers.variant).bringToBack();
    });
    mk.on("drag", () => {
      const { lng, lat } = mk.getLatLng();
      on = variants.onLine(lat, lng, v.limits[n]);
      mk.setLatLng([on.lat, on.lon]);
    });
    mk.on("dragend", () => {
      if (room) room.remove();
      const p = { lon: on.lon, lat: on.lat };
      variants.edit((vs) => (split ? (vs[i].splits[split - 1] = p) : (vs[i][n] = p)));
    });
    mk.addTo(layers.variant);
  }
};

onLanguage(() => {
  if (variants.of && variants.of === state.stage) variants.redraw();
});

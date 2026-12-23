// 7 · Menu: what the game's menu will carry for the open project, read only (menu_preview, install/menu_preview.py).
// The location (its name, flag, surface split and info box text), then its logo (logo.js), then each stage (name,
// length, start, sectors, surface split, elevation, difficulty, road width), each of its variants in a row of its own
// under it, and the pictures: the location's tile and each stage's art, chosen and placed here (pictures.js), one set
// for the stage and its variants. A value that still comes from the template the builder copies (a picture not given;
// the difficulty and road width of a Stage IR built before its estimate) is marked as the template's. A stage's difficulty
// is estimated from its pacenotes (export/difficulty.py): ±1, its inputs in the tooltip; the location's is the mean of
// its stages'.
"use strict";

const menuView = {
  data: null, // menu_preview()
  loading: false,
  error: "",
};

menuView.enter = async function () {
  if (!state.file) {
    menuView.data = null;
    menuView.render();
    return;
  }
  menuView.loading = true;
  menuView.error = "";
  pictures.forget(); // asked again: another project, or chosen since
  menuView.render();
  try {
    menuView.data = await api("menu_preview");
  } catch (e) {
    menuView.data = null;
    menuView.error = e.message;
  }
  menuView.loading = false;
  menuView.render();
};

// a value the template gives, not the stage: muted, with the template's name in its tooltip
function menuTemplate(text, template) {
  return el("span", { className: "menu-template", title: t("menu.preview.templateTitle", { template }), textContent: text });
}

// a stage's difficulty: its estimate (inputs in the tooltip), or the template's for a Stage IR built before it
function menuStageLevel(d) {
  if (!d.own) {
    return el("span", {}, menuTemplate(t("menu.preview.level", { level: d.level, template: d.template }), d.template), d.old_ir ? el("div", { className: "muted small", textContent: t("menu.preview.buildAgain") }) : "");
  }
  const band = t(`menu.preview.band.${d.band}`);
  const inputs = t("menu.preview.inputs", { tight: d.tight_per_km, corners: d.corners_per_km, width: d.width_m != null ? d.width_m : "—", snow: Math.round(d.snow_share * 100), changes: d.changes });
  return el("span", { className: "menu-estimate", title: `${inputs}\n${t("menu.preview.inferred")}`, textContent: t("menu.preview.estimate", { level: d.level, band }) });
}

// the location's: the mean of its stages' estimates, or its template's
function menuLocationLevel(loc) {
  const d = loc.difficulty;
  if (!d) return el("span", { className: "muted", textContent: "—" });
  const band = t(`menu.preview.band.${d.band}`);
  if (!d.own) return menuTemplate(t("menu.preview.levelBand", { level: d.level, band, template: loc.template }), loc.template);
  return el("span", { title: t("menu.preview.locationOf", { list: d.of.join(", ") }), textContent: t("menu.preview.levelMean", { level: d.level, band }) });
}

function menuSplit(split) {
  return split.map((s) => `${t(`menu.preview.kind.${s.kind}`, { defaultValue: s.kind })}\u00a0${+s.pct.toFixed(1)}\u00a0%`).join(" · ");
}

menuView.render = function () {
  const place = $("menu-place");
  const stages = $("menu-stages");
  const pictureBox = $("menu-pictures");
  const d = menuView.data;
  const on = !!state.file;
  place.hidden = stages.hidden = pictureBox.hidden = !on;
  pictures.showUnsaved();
  if (!on) return;
  if (!d) {
    const msg = menuView.error
      ? el("p", { className: "error small", textContent: menuView.error })
      : el("p", { className: "muted small", textContent: menuView.loading ? t("menu.preview.loading") : "" });
    place.replaceChildren(el("h3", { textContent: t("menu.preview.location") }), msg);
    stages.replaceChildren();
    pictureBox.replaceChildren();
    return;
  }
  const loc = d.location;
  const built = d.stages.some((s) => !s.no_ir);
  const field = (label, ...value) => el("div", { className: "menu-field" }, el("span", { className: "muted", textContent: label }), el("span", {}, ...value));
  place.replaceChildren(
    el("h3", { textContent: t("menu.preview.location") }),
    el("p", { className: "muted small", textContent: t("menu.preview.intro") }),
    el(
      "div",
      { className: "menu-fields" },
      field(t("menu.preview.name"), el("b", { textContent: loc.name || "—" })),
      field(
        t("menu.preview.country"),
        loc.country ? el("span", {}, el("span", { className: "flag", textContent: flagOf(loc.country) }), ` ${countryName(loc.country)}`) : "—"
      ),
      field(
        t("menu.preview.surface"),
        !built ? el("span", { className: "muted", textContent: t("menu.preview.atBuild") }) : loc.split_own ? menuSplit(loc.split) : menuTemplate(t("menu.preview.templates", { template: loc.template }), loc.template)
      ),
      field(t("menu.preview.difficulty"), menuLocationLevel(loc)),
      field(
        t("menu.preview.infoBox"),
        built ? el("span", { className: "menu-text", textContent: loc.description }) : el("span", { className: "muted", textContent: t("menu.preview.atBuild") })
      )
    )
  );
  const head = ["stage", "length", "start", "sectors", "split", "elevation", "difficulty", "width"].map((k) => el("th", { textContent: t(`menu.preview.col.${k}`) }));
  // a stage alone is one row; a stage with variants is its name over a row each for the full stage and its variants,
  // as 1 · Route's tree lists them (title: the tree's name; the game's own name under it)
  const warns = (s) => [
    // built before it was renamed: the game would list the old name, a stage the project no longer has
    s.built_name ? el("div", { className: "warn small", textContent: t("menu.preview.renamed", { name: s.built_name }) }) : "",
    s.removed ? el("div", { className: "warn small", textContent: t("menu.preview.variantRemoved") }) : "",
  ];
  const stageName = (s) => [el("b", { textContent: s.name || s.label }), s.name && s.name !== s.label ? el("span", { className: "muted", textContent: ` ${s.label}` }) : ""];
  const driven = (s, title, reverse) => [
    el("span", { className: "muted", textContent: reverse ? "← " : "→ " }),
    el("span", { textContent: title }),
    el("div", { className: "muted small", textContent: s.name || s.label }),
  ];
  const row = (s, name, cls = "") => {
    name = el("td", { className: cls ? "menu-variant" : "" }, ...name, ...warns(s));
    if (s.no_ir) {
      const why = s.error ? el("span", { className: "error", textContent: s.error }) : t("menu.preview.atBuild");
      return el("tr", { className: cls }, name, el("td", { colSpan: 7, className: "muted" }, why));
    }
    const km = s.length_km != null ? `${s.length_km.toFixed(3)} km` : "—";
    const sectors = s.sectors.map((x, i) => el("div", { textContent: t("menu.preview.sector", { n: i + 1, km: x.km.toFixed(1), kind: t(`menu.preview.kind.${x.kind}`, { defaultValue: x.kind }) }) }));
    const split = s.split_own ? menuSplit(s.split) : el("span", {}, menuSplit(s.split), " ", el("span", { className: "muted small", textContent: t("menu.preview.oneKind") }));
    const elev = s.elevation ? t("menu.preview.elev", s.elevation) : "—";
    const w = s.road_width;
    const width = !w ? "—" : w.own ? `${w.m.toFixed(1)} m` : menuTemplate(t("menu.preview.widthTemplate", { m: w.m, template: w.template }), w.template);
    return el(
      "tr",
      { className: cls },
      name,
      el("td", { textContent: km }),
      el("td", { textContent: s.start || "—" }),
      el("td", {}, ...sectors),
      el("td", {}, split),
      el("td", { textContent: elev }),
      el("td", {}, menuStageLevel(s.difficulty)),
      el("td", {}, width)
    );
  };
  const rows = d.stages.flatMap((s) =>
    !(s.variants || []).length
      ? [row(s, stageName(s))]
      : [
          el("tr", { className: "menu-group-row" }, el("td", { colSpan: 8 }, ...stageName(s), ...warns(s))),
          row({ ...s, built_name: null }, driven(s, t("route.variants.full"), false), "menu-variant-row"),
          ...s.variants.map((v) => row(v, driven(v, v.title || v.name, v.reverse), "menu-variant-row")),
        ]
  );
  stages.replaceChildren(
    el("h3", { textContent: t("menu.preview.stages") }),
    el("table", { className: "inst-table menu-table" }, el("thead", {}, el("tr", {}, ...head)), el("tbody", {}, ...rows)),
    d.stages.some((s) => (s.variants || []).length) ? el("p", { className: "muted small", textContent: t("menu.preview.variants") }) : ""
  );
  const pic = (k) => t(`menu.preview.picture.${k}`);
  const template = d.pictures.template;
  pictureBox.replaceChildren(
    el("h3", { textContent: t("menu.preview.pictures") }),
    el("p", { className: "small", textContent: t("menu.preview.generated", { list: d.pictures.generated.map(pic).join(", ") }) }),
    template.length ? el("p", { className: "small" }, menuTemplate(t("menu.preview.templatePictures", { list: template.map(pic).join(", ") }), "Wales")) : "",
    pictures.block("tile", null, t("menu.pictures.tile")),
    ...d.stages.map((s) => pictures.block("art", s.stage_id, t("menu.pictures.art", { stage: s.name || s.label })))
  );
};

onLanguage(() => menuView.render()); // after the page's own words (data-i18n)

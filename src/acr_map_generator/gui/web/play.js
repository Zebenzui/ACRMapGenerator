// 9 · Play: a session of the game chosen (stage, car, weather, start time, how wet the road is) and the game opened
// straight at that stage's service park (install/play.py). The choice is kept for the project. The job runs as Install's
// do (install.js: inst.job, install_status); the game's own state is asked for while the step is shown.
"use strict";

const playView = {
  s: null, // play_states()
  choice: null, // {stage: its id, car, weather, hour, wet}
  group: "all", // the cars listed
  game: "closed", // closed, open, stuck (install/gamewatch.py)
  shown: null, // the last job of the step, its lines shown until the choice changes or the game closes
  ending: false, // ending a stuck game
  untried: false, // the game was updated since the direct entry was checked, and it may be tried
  trying: false, // the job started tries it
  ask: false, // it was tried: was the session as chosen?
  asking: false, // pollPlayGame waits for its answer
};

const PLAY_POLL_MS = 2000;
const PLAY_ICONS = {
  clear: "☀️",
  lightClouds: "🌤️",
  heavyClouds: "☁️",
  lightFog: "🌫️",
  heavyFog: "🌁",
  lightRain: "🌦️",
  heavyRain: "🌧️",
  storm: "⛈️",
  lightSnow: "🌨️",
  heavySnow: "❄️",
  blizzard: "🌬️",
};

playView.enter = () => playView.refresh();

playView.refresh = async function () {
  let s;
  try {
    s = await api("play_states");
  } catch (e) {
    reportError(e.message);
    return;
  }
  playView.s = s;
  playView.game = s.game;
  if (s.choice) {
    playView.choice = s.choice;
    // the stage chosen last while it is there, else the one selected in the app, else the first that can be played
    const can = (o) => o && playable(playRow(o));
    if (!can(playStage())) {
      const o = [state.stage, ...state.outlines].find(can);
      playView.choice.stage = o ? o.stage_id : null;
    }
    fitWeather();
  }
  drawPlay();
  readPlayCars(s);
};
// the installed game's own cars, once read (the first time, and after an update: some seconds)
async function readPlayCars(s) {
  let cars;
  try {
    cars = await api("play_cars");
  } catch (e) {
    reportError(e.message);
    return;
  }
  if (playView.s !== s || JSON.stringify(cars) === JSON.stringify(s.cars)) return;
  s.cars = cars;
  drawPlay();
}

const playRow = (o) => (playView.s && playView.s.stages && playView.s.stages[o.label]) || null;
const playStage = () => (playView.choice && state.outlines.find((o) => o.stage_id === playView.choice.stage)) || null;
const playCar = () => playView.s.cars.find((c) => c.id === playView.choice.car) || playView.s.cars[0];
const isSnow = (w) => playView.s.snow.includes(w);
// in the game, or with a Stage IR to install from
const inGame = (r) => !!r && (r.state === "installed" || r.state === "outdated");
const playable = (r) => inGame(r) || (!!r && r.state === "none" && !r.error && !r.renamed);

// a weather the stage's region does not have goes back to a clear sky
function fitWeather() {
  const o = playStage(), r = o && playRow(o);
  if (r && !r.weathers.includes(playView.choice.weather)) playView.choice.weather = "clear";
}

// keep: false while a slider moves, kept once it is let go (its change event)
function choosePlay(change, keep = true) {
  Object.assign(playView.choice, change);
  fitWeather();
  if (!anyJob()) playView.shown = null;
  if ("hour" in change || "wet" in change) {
    drawPlaySliders(); // while one moves: the stages and cars stay as they are
    drawPlaySummary();
  } else drawPlay();
  if (keep) api("set_play", playView.choice).catch((e) => reportError(e.message));
}

// --- drawing ---
const playNum = (n) => n.toLocaleString(instLocale(), { minimumFractionDigits: 2, maximumFractionDigits: 2 });
function playTime(h) {
  const m = Math.round(h * 60);
  return `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}`;
}
function wetWord(c) {
  const how = c.wet < 0.1 ? "low" : c.wet < 0.5 ? "mid" : "high";
  return t(`play.${isSnow(c.weather) ? "snow" : "wet"}.${how}`);
}
const carName = (c) => `${c.make} ${c.name}`;

// the stage's line in a square of 100
function routeSvg(o) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 100 100");
  const tr = o.trace || [];
  if (tr.length < 2) return svg;
  const shrink = Math.cos((tr[0][1] * Math.PI) / 180);
  const xs = tr.map((p) => p[0] * shrink), ys = tr.map((p) => -p[1]);
  const least = (a) => a.reduce((m, v) => Math.min(m, v), Infinity), most = (a) => a.reduce((m, v) => Math.max(m, v), -Infinity);
  const [x0, x1, y0, y1] = [least(xs), most(xs), least(ys), most(ys)];
  const size = Math.max(x1 - x0, y1 - y0) || 1;
  const line = document.createElementNS("http://www.w3.org/2000/svg", "polyline");
  const at = (i) => `${(((xs[i] - (x0 + x1) / 2) / size) * 100 + 50).toFixed(1)},${(((ys[i] - (y0 + y1) / 2) / size) * 100 + 50).toFixed(1)}`;
  line.setAttribute("points", xs.map((_, i) => at(i)).join(" "));
  svg.append(line);
  return svg;
}

function pickButton(on, onclick, props, ...children) {
  const b = el("button", { type: "button", className: `pick${on ? " on" : ""}`, onclick, ...props }, ...children);
  b.setAttribute("aria-pressed", on);
  return b;
}

function drawPlay() {
  const s = playView.s;
  const has = !!(state.file && s && s.stages && playView.choice);
  $("play-no-file").hidden = !!state.file || !s; // one just opened: its stages come in a moment
  $("play-body").hidden = !has;
  if (!has) return;
  drawPlayStages();
  drawPlayCars();
  drawPlayWeather();
  drawPlaySliders();
  drawPlaySummary();
}

function drawPlayStages() {
  const cls = { installed: "inst-ok", outdated: "inst-old", none: "inst-old" };
  $("play-stages").replaceChildren(
    ...state.outlines.map((o) => {
      const r = playRow(o) || {};
      const ok = playable(r);
      const why = r.error || (r.renamed ? t("install.row.renamed", { name: r.renamed }) : r.state === "no_ir" ? t("play.buildFirst") : (r.why || []).join(", "));
      // in the game: it is played as it was installed, whatever its file has become
      const word = ok ? t(`install.state.${r.state}`) : r.error ? t("install.stage.fileError") : t("play.buildFirst");
      return pickButton(
        ok && playStage() === o,
        () => choosePlay({ stage: o.stage_id }),
        { disabled: !ok, title: why },
        routeSvg(o),
        el(
          "span",
          {},
          el("b", { textContent: shown(o) }),
          el("small", {}, `${playNum(r.length_km ?? o.length_km)} km · `, el("span", { className: ok ? cls[r.state] : "", textContent: word }))
        )
      );
    })
  );
}

function drawPlayCars() {
  const cars = playView.s.cars;
  const groups = ["all", ...new Set(cars.map((c) => c.group).filter(Boolean))]; // a class the app does not know has none
  $("play-groups").replaceChildren(
    ...groups.map((g) => {
      const b = el("button", { type: "button", className: g === playView.group ? "on" : "", textContent: t(`play.group.${g}`) });
      b.setAttribute("aria-pressed", g === playView.group);
      b.onclick = () => {
        playView.group = g;
        drawPlayCars();
      };
      return b;
    })
  );
  $("play-cars").replaceChildren(
    ...cars
      .filter((c) => playView.group === "all" || c.group === playView.group)
      .map((c) =>
        pickButton(
          c === playCar(),
          () => choosePlay({ car: c.id }),
          { title: carName(c) },
          el("b", { textContent: carName(c) }),
          el("small", { textContent: [c.year, t("play.power", { hp: c.hp }), ...(c.drive ? [t(`play.drive.${c.drive}`)] : [])].join(" · ") })
        )
      )
  );
}

function drawPlayWeather() {
  const o = playStage(), r = o && playRow(o);
  const kinds = r ? r.weathers : playView.s.weathers.filter((w) => !isSnow(w));
  const region = r && wxInfo() && wxInfo().regions[r.region];
  $("play-weather-note").textContent = region ? t(kinds.some(isSnow) ? "play.weather.region" : "play.weather.noSnow", { region: region.name }) : "";
  $("play-weather").replaceChildren(
    ...kinds.map((w) =>
      pickButton(w === playView.choice.weather, () => choosePlay({ weather: w }), {}, el("i", { textContent: PLAY_ICONS[w] }), el("b", { textContent: t(`play.weather.${w}`) }))
    )
  );
}

function drawPlaySliders() {
  const c = playView.choice, snow = isSnow(c.weather);
  $("play-hour").value = c.hour;
  $("play-hour-v").textContent = playTime(c.hour);
  $("play-wet").value = c.wet;
  $("play-wet-v").textContent = wetWord(c);
  $("play-wet-name").textContent = t(snow ? "play.snow" : "play.wet");
  $("play-wet").classList.toggle("snow", snow);
  $("play-wet-ticks").replaceChildren(...["low", "mid", "high"].map((k) => el("span", { textContent: t(`play.${snow ? "snow" : "wet"}.${k}`) })));
}

// the sky over the summary: by the hour and the weather
function playSky(c) {
  if (c.hour < 6 || c.hour > 21) return "#070b1c, #1b2444";
  const grey = c.weather !== "clear" && c.weather !== "lightClouds";
  if (c.hour < 8 || c.hour > 18.8) return grey ? "#2c3150, #6b5a68" : "#3a3f78, #d9825a";
  return grey ? "#55636f, #8b979f" : "#2f7cc4, #8cc4ea";
}

function drawPlaySummary() {
  const c = playView.choice, o = playStage();
  const view = $("play-view");
  view.style.background = `linear-gradient(${playSky(c)})`;
  view.classList.toggle("rain", /Rain|storm/.test(c.weather));
  const r = o && playRow(o);
  view.replaceChildren(
    ...(o
      ? [routeSvg(o), el("div", {}, el("b", { textContent: placeOf(o) || shown(o) }), `${codeOf(o)} · ${playNum(r.length_km ?? o.length_km)} km`)]
      : [])
  );
  const line = (key, value) => [el("dt", { textContent: t(key) }), el("dd", { textContent: value })];
  $("play-sum").replaceChildren(
    ...line("play.car", carName(playCar())),
    ...line("play.weather", t(`play.weather.${c.weather}`)),
    ...line("play.hour", playTime(c.hour)),
    ...line(isSnow(c.weather) ? "play.snow" : "play.wet", wetWord(c))
  );
  drawPlayGo();
}

// what the job does, in the page's words: the install's steps as one, the session made, the game opened
function playLines(j) {
  const of = (steps) => {
    const st = steps.map((x) => x.status);
    return st.includes("failed") ? "failed" : st.includes("cancelled") ? "cancelled" : st.includes("running") ? "running" : st.every((x) => x === "done") ? "done" : st.includes("done") ? "running" : "waiting";
  };
  const own = ["prepare", "open"];
  const put = j.steps.filter((x) => !own.includes(x.step));
  return [...(put.length ? [["install", of(put)]] : []), ...own.flatMap((k) => (j.steps.some((x) => x.step === k) ? [[k, of(j.steps.filter((x) => x.step === k))]] : []))];
}
const PLAY_MARKS = { done: "✓", failed: "✗", cancelled: "–", running: "◌", waiting: "·" };

function drawPlayGo() {
  const o = playStage(), r = o && playRow(o);
  const j = inst.job && inst.job.running ? (inst.job.kind === "play" ? inst.job : null) : playView.shown;
  const running = !!(j && j.running);
  const opened = !!j && j.state === "done" && !playUntried(j) && playView.game !== "closed";
  const stuck = playView.game === "stuck" && !running;
  const untried = playView.untried && !running && !stuck && playView.game === "closed";
  const missing = playView.s.missing;
  const box = $("play-state");
  const out = [];
  if (playView.ask && !running) {
    const answer = (good) => () => answerPlay(good);
    out.push(
      el(
        "div",
        { className: "play-note" },
        el("b", { textContent: t("play.tried") }),
        el("div", { textContent: t("play.tried.why") }),
        el("div", { className: "play-answers" }, el("button", { type: "button", textContent: t("play.tried.yes"), onclick: answer(true) }), el("button", { type: "button", textContent: t("play.tried.no"), onclick: answer(false) }))
      )
    );
  } else if (untried) out.push(el("div", { className: "play-note" }, el("b", { textContent: t("play.untried") }), el("div", { textContent: t("play.untried.why") })));
  if (stuck) out.push(el("div", { className: "play-note" }, el("b", { textContent: t("play.stuck") }), el("div", { textContent: t("play.stuck.why") })));
  else if (playView.game !== "closed" && !running && !opened) out.push(el("div", { className: "play-note", textContent: t("play.open") }));
  if (missing.length && !running) {
    const a = el("a", { href: "#", textContent: `${STEP.install} · ${t("steps.install")}` });
    a.onclick = (e) => {
      e.preventDefault();
      setStep(STEP.install);
    };
    out.push(el("div", { className: "play-note" }, `${t("play.missing", { what: missing.map((q) => (REQ_TITLES.includes(q.key) ? t(`install.req.${q.key}`) : q.title)).join(", ") })} `, a));
  }
  if (j && (running || opened || j.state === "failed") && !stuck) {
    const at = j.kind === "play" ? playLines(j) : [];
    out.push(
      el("ul", { className: "play-steps" }, ...at.map(([k, st]) => el("li", { className: st }, el("span", { textContent: PLAY_MARKS[st] }), t(`play.step.${k}`))))
    );
    if (opened) out.push(el("p", { textContent: t(j.exit_code === 4 ? "play.openedMenus.changed" : playMenus(j) ? "play.openedMenus" : "play.opened") }));
    if (j.state === "failed") out.push(el("p", { className: "error", textContent: failReasons(j) }));
  }
  box.replaceChildren(...out);

  const put = !!r && !inGame(r);
  const go = $("play-go"), update = $("play-update"), cancel = $("play-cancel");
  go.textContent = running ? t("play.go.running") : stuck ? t("play.go.stuck") : t(untried ? "play.go.try" : put ? "play.go.install" : "play.go");
  const can = !anyJob() && !missing.length && !!o && playable(r) && !playView.ending;
  go.disabled = !can || playView.game === "open";
  update.hidden = running || !(r && r.state === "outdated" && !r.error && !r.renamed);
  update.disabled = !can || playView.game !== "closed";
  update.title = r && r.why ? r.why.join(", ") : "";
  cancel.hidden = !running;
  $("play-menus").classList.toggle("off", anyJob() || playView.game !== "closed");
  $("play-note").hidden = untried; // "no time is uploaded" was not checked with this version of the game
  $("play-note").textContent = running || opened ? t("play.nextTime") : t(put ? "play.note.install" : "play.note");
}
// exit codes 4 and 5: the game changed since the direct entry was checked (install/jobs.py NOT_FITTING, UNTRIED)
const playUntried = (j) => j.kind === "play" && j.exit_code === 5; // not opened: the player is asked whether to try
// opened with its menus: asked for, or the session does not fit the game
const playMenus = (j) => j.exit_code === 4 || !j.steps.some((x) => x.step === "prepare");

// --- the job ---
async function startPlay(putIn) {
  const o = playStage();
  if (!o) return;
  if (putIn && !startsOk([o], playRow)) return;
  if (playView.game === "stuck") {
    playView.ending = true;
    drawPlayGo();
    try {
      playView.game = (await api("play_end_stuck")).game;
    } catch (e) {
      reportError(e.message);
      return;
    } finally {
      playView.ending = false;
      drawPlayGo();
    }
  }
  await runPlay("play", o.label, { ...playView.choice, car: playCar().id }, putIn, playView.untried);
}
// whether the session tried with an updated game was as chosen: kept, or asked again the next time
async function answerPlay(good) {
  playView.ask = false;
  if (good) {
    playView.untried = false;
    await api("play_found_good").catch((e) => reportError(e.message));
  }
  drawPlayGo();
}
async function runPlay(call, ...args) {
  try {
    const job = await api(call, ...args);
    playView.shown = null;
    playView.ask = false;
    playView.trying = call === "play" && playView.untried;
    watchInstallJob(job, []); // install.js
  } catch (e) {
    playView.shown = { kind: "play", state: "failed", steps: [], error: e.message, reasons: [] };
    reportError(e.message);
  }
  drawPlayGo();
}
// install.js's poll: the job as it goes, and once more when it has ended
playView.onJob = function (j) {
  if (!j.running) {
    playView.shown = j;
    if (j.state === "done" && !playUntried(j)) playView.game = "open";
    if (j.state === "done" && j.steps.some((x) => x.step === "prepare")) {
      playView.ask = playView.trying && j.exit_code === 0;
      playView.untried = playView.ask || playUntried(j); // until it is found good
    }
    playView.trying = false;
  }
  if (playView.s && playView.choice && state.stepNo === STEP.play) drawPlayGo();
};

// the game opened or closed while the step is shown
async function pollPlayGame() {
  if (state.stepNo !== STEP.play || document.hidden || !playView.s || playView.asking || playView.ending) return;
  playView.asking = true;
  try {
    const now = await window.pywebview.api.play_game();
    if (now === playView.game) return;
    playView.game = now;
    if (now === "closed" && !anyJob()) playView.shown = null;
    if (playView.choice) drawPlayGo();
  } catch (_) {
    // asked again in a moment
  } finally {
    playView.asking = false;
  }
}

onLanguage(() => playView.s && drawPlay());

window.addEventListener("pywebviewready", () => {
  setInterval(pollPlayGame, PLAY_POLL_MS);
  const hour = (e) => ({ hour: Math.min(+e.target.value, 23.99) }), wet = (e) => ({ wet: +e.target.value });
  $("play-hour").oninput = (e) => choosePlay(hour(e), false);
  $("play-hour").onchange = (e) => choosePlay(hour(e));
  $("play-wet").oninput = (e) => choosePlay(wet(e), false);
  $("play-wet").onchange = (e) => choosePlay(wet(e));
  $("play-go").onclick = () => {
    const o = playStage(), r = o && playRow(o);
    startPlay(!!r && !inGame(r));
  };
  $("play-update").onclick = () => startPlay(true);
  $("play-cancel").onclick = async () => {
    await window.pywebview.api.install_cancel();
    pollInstall();
  };
  $("play-menus").onclick = (e) => {
    e.preventDefault();
    if (!anyJob() && playView.game === "closed") runPlay("play_menus");
  };
});

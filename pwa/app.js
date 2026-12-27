"use strict";

const $ = (id) => document.getElementById(id);
const CFG_KEY = "bc_config";
const MEM_KEY = "bc_memory";
const LOG_KEY = "bc_journal";
const RING_LEN = 2 * Math.PI * 104;

const state = {
  running: false,
  connecting: false,
  client: null,
  spec: null,
  detector: null,
  model: null,
  strategy: null,
  risk: null,
  ticks: [],
  spikes: [],
  account: null,
  lastSignal: { phase: "standby", action: "hold", side: "flat", reason: "Select a symbol in EA setup, then start the EA bot." },
  config: loadConfig(),
};

const ACTION_LABEL = {
  hold: "Holding",
  open_drift: "Ride drift",
  open_spike: "Open spike entry",
  close_all: "Close position",
  blocked: "Blocked by risk manager",
};

function loadConfig() {
  const base = {
    symbol: "BOOM1000",
    token: "",
    lots: 0.1,
    sl: 0,
    tp: 0,
    strategy: Object.assign({}, BC.DEFAULT_STRATEGY),
    risk: Object.assign({}, BC.DEFAULT_RISK),
  };
  try {
    const raw = JSON.parse(localStorage.getItem(CFG_KEY) || "null");
    if (!raw) return base;
    return {
      symbol: raw.symbol || base.symbol,
      token: raw.token || "",
      lots: Number(raw.lots ?? base.lots),
      sl: Number(raw.sl ?? 0),
      tp: Number(raw.tp ?? 0),
      strategy: Object.assign({}, BC.DEFAULT_STRATEGY, raw.strategy || {}),
      risk: Object.assign({}, BC.DEFAULT_RISK, raw.risk || {}),
    };
  } catch {
    return base;
  }
}

function saveConfig() {
  try {
    localStorage.setItem(CFG_KEY, JSON.stringify(state.config));
  } catch {}
}

function loadMemory(symbol) {
  try {
    const all = JSON.parse(localStorage.getItem(MEM_KEY) || "{}");
    return (all[symbol] || []).map(Number).filter((n) => n > 0);
  } catch {
    return [];
  }
}

function saveMemory(symbol, intervals) {
  const all = (() => {
    try {
      return JSON.parse(localStorage.getItem(MEM_KEY) || "{}");
    } catch {
      return {};
    }
  })();
  all[symbol] = intervals.slice(-2000);
  try {
    localStorage.setItem(MEM_KEY, JSON.stringify(all));
  } catch {}
}

function renderLogLine(timeText, msg, kind) {
  const box = $("logBox");
  const empty = box.querySelector(".log-empty");
  if (empty) empty.remove();
  const line = document.createElement("div");
  line.className = "log-line" + (kind && kind !== "info" ? " " + kind : "");
  const t = document.createElement("time");
  t.textContent = timeText;
  const s = document.createElement("span");
  s.textContent = msg;
  line.appendChild(t);
  line.appendChild(s);
  box.prepend(line);
  while (box.children.length > 80) box.removeChild(box.lastChild);
}

function logMsg(msg, kind = "info") {
  const timeText = new Date().toLocaleTimeString();
  renderLogLine(timeText, msg, kind);
  try {
    const hist = JSON.parse(localStorage.getItem(LOG_KEY) || "[]");
    hist.unshift({ t: timeText, m: msg, k: kind });
    localStorage.setItem(LOG_KEY, JSON.stringify(hist.slice(0, 60)));
  } catch {}
}

function restoreLog() {
  const box = $("logBox");
  let hist = [];
  try {
    hist = JSON.parse(localStorage.getItem(LOG_KEY) || "[]");
  } catch {
    hist = [];
  }
  if (!Array.isArray(hist) || !hist.length) return;
  const empty = box.querySelector(".log-empty");
  if (empty) empty.remove();
  for (const item of hist.slice(0, 40).reverse()) {
    if (typeof item === "string") renderLogLine("", item, "info");
    else if (item && typeof item === "object") renderLogLine(item.t || "", item.m || "", item.k || "info");
  }
}

let toastTimer = null;
function toast(msg) {
  const el = $("toast");
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 2200);
}

function setConn(on, text) {
  $("connDot").className = "dot" + (on ? " on" : "");
  $("connText").textContent = text;
}

function setSideTag(side) {
  const el = $("sideTag");
  el.className = "tag " + (side === "buy" ? "buy" : side === "sell" ? "sell" : "flat");
  el.textContent = (side || "flat").toLowerCase();
}

function setPhasePill(phase) {
  const pill = $("phasePill");
  const p = phase || "standby";
  pill.textContent = p;
  pill.className = "phase " + (p === "standby" ? "warmup" : p);
  $("ringWrap").dataset.phase = p;
}

function updatePhaseRail(phase) {
  document.querySelectorAll("#phaseRail .phase-step").forEach((el) => {
    el.classList.toggle("active", el.getAttribute("data-step") === phase);
  });
}

function updateSymbolLabels(spec) {
  if (!spec) return;
  $("symTitle").textContent = spec.label;
  $("symKind").textContent = `${spec.kind === "boom" ? "spikes upward" : "spikes downward"} · mean ${spec.meanInterval} ticks`;
  const pill = $("symPill");
  pill.textContent = spec.key;
  pill.className = "pill " + spec.kind;
}

function renderLive() {
  const model = state.model;
  const spec = state.spec;
  const det = state.detector;
  const cd = model && spec && det
    ? BC.buildCountdown(spec, model, det.ticksSinceSpike, det.totalTicks, det.spikeCount)
    : null;

  if (cd) {
    const progress = Math.min(1, cd.progress);
    $("sinceNum").textContent = cd.ticksSinceSpike.toLocaleString();
    $("ringFg").style.strokeDashoffset = String(RING_LEN * (1 - progress));
    setPhasePill(cd.phase);
    $("expLeft").textContent = Math.round(cd.expectedRemaining).toLocaleString();
    $("p25").textContent = (cd.pNext25 * 100).toFixed(1) + "%";
    $("p50").textContent = (cd.pNext50 * 100).toFixed(1) + "%";
    $("spikesSeen").textContent = String(cd.spikeCount);
    $("meanInt").textContent = String(Math.round(cd.meanInterval));
    $("modelSamples").textContent = String(cd.modelSamples);
  } else {
    $("sinceNum").textContent = "0";
    $("ringFg").style.strokeDashoffset = String(RING_LEN);
    $("expLeft").textContent = "—";
    $("p25").textContent = "—";
    $("p50").textContent = "—";
    $("spikesSeen").textContent = "0";
    $("meanInt").textContent = "—";
    $("modelSamples").textContent = "0";
    setPhasePill("standby");
  }

  const sig = state.lastSignal;
  const label = ACTION_LABEL[sig.action] || sig.action || "hold";
  const side = sig.side && sig.side !== "flat" ? ` · ${sig.side}` : "";
  $("signalText").textContent = sig.phase === "standby" ? "standby" : label + side;
  $("signalReason").textContent = sig.reason || "—";
  setSideTag(sig.side);
  updatePhaseRail(sig.phase);

  if (state.ticks.length) {
    $("lastPrice").textContent = String(state.ticks[state.ticks.length - 1][1]);
    $("bufLen").textContent = String(state.ticks.length);
  }

  let mem = [];
  try {
    mem = spec ? loadMemory(spec.key) : [];
  } catch {}
  $("memSamples").textContent = String(mem.length);
  $("memMean").textContent = mem.length
    ? String(Math.round(mem.reduce((a, b) => a + b, 0) / mem.length))
    : "—";
}

function drawChart() {
  const canvas = $("tickChart");
  const ctx = canvas.getContext("2d");
  const W = canvas.width;
  const H = canvas.height;
  ctx.clearRect(0, 0, W, H);

  const padL = 64;
  const padR = 22;
  const padT = 26;
  const padB = 38;
  const ticks = state.ticks.slice(-260);
  const gridColor = "rgba(196,226,220,.09)";
  const labelColor = "rgba(147,173,167,.85)";

  if (ticks.length < 2) {
    ctx.strokeStyle = gridColor;
    ctx.lineWidth = 1;
    for (let i = 0; i <= 4; i++) {
      const y = padT + (i / 4) * (H - padT - padB);
      ctx.beginPath();
      ctx.moveTo(padL, y);
      ctx.lineTo(W - padR, y);
      ctx.stroke();
    }
    ctx.fillStyle = labelColor;
    ctx.font = "20px 'Avenir Next', 'Segoe UI', system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("waiting for real Deriv ticks…", W / 2, H / 2);
    return;
  }

  const prices = ticks.map((t) => t[1]);
  const min = Math.min(...prices);
  const max = Math.max(...prices);
  const span = Math.max(max - min, 1e-9);
  const x = (i) => padL + (i / (ticks.length - 1)) * (W - padL - padR);
  const y = (p) => H - padB - ((p - min) / span) * (H - padT - padB);

  ctx.font = "16px 'Avenir Next', 'Segoe UI', system-ui, sans-serif";
  ctx.textAlign = "right";
  ctx.textBaseline = "middle";
  for (let i = 0; i <= 4; i++) {
    const gy = padT + (i / 4) * (H - padT - padB);
    ctx.strokeStyle = gridColor;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(padL, gy);
    ctx.lineTo(W - padR, gy);
    ctx.stroke();
    const val = max - (i / 4) * span;
    ctx.fillStyle = labelColor;
    ctx.fillText(val.toFixed(3), padL - 10, gy);
  }

  const grad = ctx.createLinearGradient(0, padT, 0, H - padB);
  grad.addColorStop(0, "rgba(93,217,200,.28)");
  grad.addColorStop(1, "rgba(93,217,200,0)");
  ctx.beginPath();
  ctx.moveTo(x(0), y(prices[0]));
  for (let i = 1; i < prices.length; i++) ctx.lineTo(x(i), y(prices[i]));
  ctx.strokeStyle = "#5dd9c8";
  ctx.lineWidth = 3;
  ctx.lineJoin = "round";
  ctx.stroke();
  ctx.lineTo(x(prices.length - 1), H - padB);
  ctx.lineTo(x(0), H - padB);
  ctx.closePath();
  ctx.fillStyle = grad;
  ctx.fill();

  const firstIdx = ticks[0][2] || 0;
  const up = state.spec && state.spec.kind === "boom";
  for (const s of state.spikes) {
    const i = s - firstIdx;
    if (i < 0 || i >= ticks.length) continue;
    const px = x(i);
    const py = y(prices[i]);
    ctx.strokeStyle = up ? "rgba(66,217,156,.4)" : "rgba(255,113,128,.4)";
    ctx.lineWidth = 1.5;
    ctx.setLineDash([4, 6]);
    ctx.beginPath();
    ctx.moveTo(px, padT);
    ctx.lineTo(px, H - padB);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = up ? "#42d99c" : "#ff7180";
    ctx.beginPath();
    if (up) {
      ctx.moveTo(px, py - 7);
      ctx.lineTo(px - 9, py - 23);
      ctx.lineTo(px + 9, py - 23);
    } else {
      ctx.moveTo(px, py + 7);
      ctx.lineTo(px - 9, py + 23);
      ctx.lineTo(px + 9, py + 23);
    }
    ctx.closePath();
    ctx.fill();
  }

  const last = prices[prices.length - 1];
  ctx.fillStyle = "#f4b94f";
  ctx.beginPath();
  ctx.arc(x(prices.length - 1), y(last), 4.5, 0, Math.PI * 2);
  ctx.fill();
  ctx.textAlign = "left";
  ctx.textBaseline = "bottom";
  ctx.font = "16px 'Avenir Next', 'Segoe UI', system-ui, sans-serif";
  ctx.fillStyle = "#eef6f2";
  const lx = Math.min(x(prices.length - 1) + 10, W - padR - 84);
  ctx.fillText(last.toFixed(3), lx, Math.max(padT + 16, y(last) - 8));
}

function onLiveTick(epoch, price) {
  const det = state.detector;
  if (!det) return;
  const index = det.totalTicks + 1;
  const interval = det.ticksSinceSpike + 1;
  const spiked = det.update(price);
  state.ticks.push([epoch, price, index]);
  if (state.ticks.length > 800) state.ticks.splice(0, state.ticks.length - 800);

  if (spiked) {
    state.spikes.push(index);
    if (state.spikes.length > 40) state.spikes.shift();
    state.model.addInterval(interval);
    saveMemory(state.spec.key, state.model.intervals);
    const sig = state.strategy.onSpike();
    state.lastSignal = sig;
    logMsg(`Spike detected — ${interval} ticks since the previous one.`, "spike");
    renderLive();
    drawChart();
    return;
  }

  const cd = BC.buildCountdown(state.spec, state.model, det.ticksSinceSpike, det.totalTicks, det.spikeCount);
  const sig = state.strategy.onCountdown(cd);
  state.lastSignal = sig;
  if (sig.action === "close_all") {
    logMsg(`${sig.phase}: ${sig.reason}`, "action");
  } else if (sig.action === "open_spike" || sig.action === "open_drift") {
    const kind = sig.action === "open_spike" ? "spike" : "action";
    logMsg(`${sig.phase}: ${sig.action.replace("_", " ")} ${sig.side} — ${sig.reason}`, kind);
    maybeTrade(sig);
  }
  renderLive();
  if (state.ticks.length % 3 === 0) drawChart();
}

function maybeTrade(sig) {
  const cfg = state.config;
  if (!cfg.token) {
    if (!state._warnedNoToken) {
      state._warnedNoToken = true;
      logMsg("No API token — signals only, orders disabled. Add one in Setup.", "error");
    }
    return;
  }
  if (!state.client || !state.risk) return;
  const equity = Number((state.account && state.account.balance) || 0);
  if (equity > 0) state.risk.onEquity(equity);
  const now = Date.now() / 1000;
  const [ok, why] = state.risk.checkOpen(cfg.lots, 0, equity, now);
  if (!ok) {
    state.lastSignal = { phase: sig.phase, action: "blocked", side: sig.side, reason: why };
    logMsg("Order blocked — " + why, "error");
    return;
  }
  state.client
    .openContract(state.spec.key, sig.side, cfg.lots)
    .then((data) => {
      state.risk.registerOpen(now);
      logMsg(`Order sent: ${sig.side} ${cfg.lots} lots (contract ${data.contract_id || "?"}).`, "action");
    })
    .catch((e) => logMsg("Order error: " + e.message, "error"));
}

async function startAgent() {
  if (state.running || state.connecting) return;
  const cfg = state.config;
  let spec;
  try {
    spec = BC.resolveSymbol(cfg.symbol);
  } catch (e) {
    logMsg("Unknown symbol: " + cfg.symbol, "error");
    return;
  }
  state.connecting = true;
  state._warnedNoToken = false;
  state.spec = spec;
  state.detector = new BC.SpikeDetector(spec);
  state.model = new BC.IntervalModel(spec);
  state.model.addIntervals(loadMemory(spec.key));
  state.strategy = new BC.PreSpikeStrategy(spec, cfg.strategy);
  state.risk = new BC.RiskGuardian(cfg.risk);
  state.ticks = [];
  state.spikes = [];
  state.account = null;
  state.lastSignal = { phase: "standby", action: "hold", side: "flat", reason: "Connecting to real Deriv ticks…" };
  const client = new DerivClient();
  state.client = client;

  $("btnStart").disabled = true;
  $("btnStop").disabled = false;
  $("btnStart").textContent = "Connecting EA…";
  setConn(false, "connecting");
  updateSymbolLabels(spec);
  renderLive();
  drawChart();
  logMsg(`Connecting EA to Deriv for ${spec.label}…`);

  try {
    await client.connect();
    if (!state.connecting || state.client !== client) {
      client.close();
      return;
    }
    setConn(true, "authorizing");
    if (cfg.token) {
      const acct = await client.authorize(cfg.token);
      if (!state.connecting || state.client !== client) {
        client.close();
        return;
      }
      state.account = acct;
      logMsg(`Authorized as ${acct.loginid || "account"} · balance ${acct.balance ?? "?"}.`);
    } else {
      logMsg("No API token — live ticks only, orders disabled.");
    }
    await client.subscribeTicks(spec.key, (tick) => {
      onLiveTick(Number(tick.epoch), Number(tick.quote));
    });
    if (!state.connecting || state.client !== client) {
      client.close();
      return;
    }
    state.running = true;
    state.connecting = false;
    $("btnStart").textContent = "Start EA bot";
    $("btnStop").disabled = false;
    setConn(true, "EA live");
    logMsg(`EA bot running on ${spec.key} — real Deriv ticks.`, "action");
  } catch (e) {
    if (state.client !== client) return;
    state.running = false;
    state.connecting = false;
    client.close();
    state.client = null;
    $("btnStart").disabled = false;
    $("btnStop").disabled = true;
    $("btnStart").textContent = "Start EA bot";
    setConn(false, "offline");
    setPhasePill("standby");
    logMsg("Failed to connect: " + (e && e.message ? e.message : e), "error");
  }
  renderLive();
}

function stopAgent() {
  state.running = false;
  state.connecting = false;
  if (state.client) {
    state.client.close();
    state.client = null;
  }
  $("btnStart").disabled = false;
  $("btnStop").disabled = true;
  $("btnStart").textContent = "Start EA bot";
  setConn(false, "offline");
  state.lastSignal = { phase: "standby", action: "hold", side: "flat", reason: "EA bot stopped." };
  setPhasePill("standby");
  updatePhaseRail(null);
  setSideTag("flat");
  logMsg("EA bot stopped.");
  renderLive();
}

function bindTabs() {
  document.querySelectorAll("nav button").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("nav button").forEach((b) => {
        b.classList.remove("active");
        b.setAttribute("aria-selected", "false");
      });
      btn.classList.add("active");
      btn.setAttribute("aria-selected", "true");
      const view = btn.getAttribute("data-view");
      document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
      $("view-" + view).classList.add("active");
      if (view === "chart") drawChart();
      if (view === "setup") fillSetup();
    });
  });
}

function numOr(value, fallback) {
  const n = Number(value);
  return Number.isFinite(n) ? n : fallback;
}

function fillSetup() {
  const sel = $("cfgSymbol");
  if (!sel.options.length) {
    for (const s of BC.SYMBOLS) {
      const o = document.createElement("option");
      o.value = s.key;
      o.textContent = `${s.label} · ${s.kind} · mean ${s.meanInterval} ticks`;
      sel.appendChild(o);
    }
  }
  const c = state.config;
  sel.value = c.symbol;
  $("cfgToken").value = c.token;
  $("cfgLots").value = c.lots;
  $("cfgSL").value = c.sl;
  $("cfgTP").value = c.tp;
  $("cfgArm").value = c.strategy.armPNext25;
  $("cfgEntry").value = c.strategy.spikePNext25;
  $("cfgTimeout").value = c.strategy.spikeTimeout;
  $("cfgCool").value = c.strategy.cooldownTicks;
  $("cfgDrift").value = c.strategy.driftMinProgress;
  $("cfgAttempts").value = c.strategy.maxSpikeAttempts;
  $("cfgMaxLots").value = c.risk.maxLots;
  $("cfgMaxTrades").value = c.risk.maxTradesPerDay;
  $("cfgMaxLoss").value = c.risk.maxDailyLoss;
  $("cfgMaxDd").value = c.risk.maxDrawdown;
}

function saveSetup() {
  const c = state.config;
  c.symbol = $("cfgSymbol").value;
  c.token = $("cfgToken").value.trim();
  c.lots = Math.max(0.01, numOr($("cfgLots").value, c.lots || 0.1));
  c.sl = Math.max(0, numOr($("cfgSL").value, 0));
  c.tp = Math.max(0, numOr($("cfgTP").value, 0));
  const clamp01 = (v, f) => Math.max(0, Math.min(1, numOr(v, f)));
  c.strategy.armPNext25 = clamp01($("cfgArm").value, c.strategy.armPNext25);
  c.strategy.spikePNext25 = clamp01($("cfgEntry").value, c.strategy.spikePNext25);
  c.strategy.spikeTimeout = Math.max(1, Math.round(numOr($("cfgTimeout").value, c.strategy.spikeTimeout)));
  c.strategy.cooldownTicks = Math.max(0, Math.round(numOr($("cfgCool").value, c.strategy.cooldownTicks)));
  c.strategy.driftMinProgress = clamp01($("cfgDrift").value, c.strategy.driftMinProgress);
  c.strategy.maxSpikeAttempts = Math.max(1, Math.round(numOr($("cfgAttempts").value, c.strategy.maxSpikeAttempts)));
  c.risk.maxLots = Math.max(0, numOr($("cfgMaxLots").value, c.risk.maxLots));
  c.risk.maxTradesPerDay = Math.max(1, Math.round(numOr($("cfgMaxTrades").value, c.risk.maxTradesPerDay)));
  c.risk.maxDailyLoss = Math.max(0, numOr($("cfgMaxLoss").value, c.risk.maxDailyLoss));
  c.risk.maxDrawdown = Math.max(0, numOr($("cfgMaxDd").value, c.risk.maxDrawdown));
  saveConfig();
  if (!state.running && !state.connecting) {
    try {
      state.spec = BC.resolveSymbol(c.symbol);
      updateSymbolLabels(state.spec);
    } catch {}
  }
  logMsg("EA settings saved.");
  toast("EA settings saved");
  renderLive();
}

async function runBacktest() {
  const btn = $("btnBacktest");
  const status = $("btStatus");
  btn.disabled = true;
  status.className = "status-line";
  status.textContent = "Downloading real Deriv ticks…";
  let client = null;
  try {
    const spec = BC.resolveSymbol(state.config.symbol);
    client = new DerivClient();
    await client.connect();
    const count = Number($("btCount").value);
    status.textContent = `Replaying ${count.toLocaleString()} real ticks for ${spec.key}…`;
    const rows = await client.history(spec.key, count);
    if (!rows.length) throw new Error("no ticks returned");
    const res = BC.runBacktest(spec, rows, {
      lots: state.config.lots,
      intervals: loadMemory(spec.key),
      strategy: state.config.strategy,
    });
    $("btTicks").textContent = String(res.ticks);
    $("btSpikes").textContent = String(res.spikes);
    $("btTrades").textContent = String(res.trades);
    $("btWin").textContent = (res.winRate * 100).toFixed(1) + "%";
    $("btPnl").textContent = String(res.totalPnl);
    $("btDd").textContent = String(res.maxDrawdown);
    $("btP50").textContent = String(res.intervalP50);
    $("btP90").textContent = String(res.intervalP90);
    if (res.events && res.events.length) {
      const ints = res.events.map((e) => e.interval).filter((n) => n > 0);
      if (ints.length) saveMemory(spec.key, loadMemory(spec.key).concat(ints));
    }
    status.className = "status-line ok";
    status.textContent = `Test complete — ${res.spikes} spikes, ${res.trades} trades, P/L ${res.totalPnl}.`;
    logMsg(`Strategy test done: ${res.spikes} spikes, ${res.trades} trades, P/L ${res.totalPnl}.`, "action");
  } catch (e) {
    const msg = e && e.message ? e.message : String(e);
    status.className = "status-line err";
    status.textContent = "Strategy test failed: " + msg;
    logMsg("Strategy test failed: " + msg, "error");
  } finally {
    if (client) client.close();
    btn.disabled = false;
  }
}

function init() {
  bindTabs();
  fillSetup();
  try {
    state.spec = BC.resolveSymbol(state.config.symbol);
    updateSymbolLabels(state.spec);
  } catch {}
  restoreLog();
  $("btnStart").addEventListener("click", startAgent);
  $("btnStop").addEventListener("click", stopAgent);
  $("btnSave").addEventListener("click", saveSetup);
  $("btnBacktest").addEventListener("click", runBacktest);
  $("btnForget").addEventListener("click", () => {
    const key = (state.running || state.connecting) && state.spec ? state.spec.key : state.config.symbol;
    saveMemory(key, []);
    if (state.model && state.spec && state.spec.key === key) state.model.intervals = [];
    logMsg("Cleared learned model for " + key + ".");
    toast("Learned model cleared");
    renderLive();
  });
  renderLive();
  drawChart();
  setInterval(() => {
    if (state.running) renderLive();
  }, 900);
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("./sw.js").catch(() => {});
    });
  }
}

init();

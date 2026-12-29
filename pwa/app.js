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
  lastEquity: 0,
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

const PRESETS = {
  conservative: { armPNext25: 0.45, spikePNext25: 0.65, spikeTimeout: 40, cooldownTicks: 30, driftMinProgress: 0.25, maxSpikeAttempts: 1 },
  balanced: { armPNext25: 0.35, spikePNext25: 0.50, spikeTimeout: 60, cooldownTicks: 20, driftMinProgress: 0.15, maxSpikeAttempts: 1 },
  aggressive: { armPNext25: 0.25, spikePNext25: 0.35, spikeTimeout: 80, cooldownTicks: 10, driftMinProgress: 0.08, maxSpikeAttempts: 2 },
};

function setText(id, value) {
  const el = $(id);
  if (el) el.textContent = value;
}

function setStyle(id, prop, value) {
  const el = $(id);
  if (el && el.style) el.style[prop] = value;
}

function formatMoney(value, signed) {
  const n = Number(value) || 0;
  const sign = signed && n > 0 ? "+" : n < 0 ? "-" : "";
  return sign + "$" + Math.abs(n).toFixed(2);
}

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
  if (!box) return;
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
  if (!box) return;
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
  if (!el) return;
  el.textContent = msg;
  el.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove("show"), 2200);
}

function setConn(on, text) {
  const dot = $("connDot");
  if (dot) dot.className = "dot" + (on ? " on" : "");
  setText("connText", text);
}

function setSideTag(side) {
  const el = $("sideTag");
  if (!el) return;
  el.className = "tag " + (side === "buy" ? "buy" : side === "sell" ? "sell" : "flat");
  el.textContent = (side || "flat").toLowerCase();
}

function setPhasePill(phase) {
  const pill = $("phasePill");
  if (!pill) return;
  const p = phase || "standby";
  pill.textContent = p;
  pill.className = "phase " + (p === "standby" ? "warmup" : p);
  const wrap = $("ringWrap");
  if (wrap) wrap.dataset.phase = p;
}

function updatePhaseRail(phase) {
  document.querySelectorAll("#phaseRail .phase-step").forEach((el) => {
    el.classList.toggle("active", el.getAttribute("data-step") === phase);
  });
}

function updateSymbolLabels(spec) {
  if (!spec) return;
  setText("symTitle", spec.label);
  setText("symKind", `${spec.kind === "boom" ? "spikes upward" : "spikes downward"} · mean ${spec.meanInterval} ticks`);
  const pill = $("symPill");
  if (pill) {
    pill.textContent = spec.key;
    pill.className = "pill mono " + spec.kind;
  }
  setText("sideSymbol", spec.key);
}

function updateAccountUi() {
  const acct = state.account;
  if (acct) {
    const bal = Number(acct.balance);
    const text = Number.isFinite(bal) ? formatMoney(bal, false) : "—";
    setText("accBalance", text);
    setText("accBalanceBig", text);
    setText("accLogin", acct.loginid || "—");
    setText("accCurrency", acct.currency || "USD");
  } else {
    setText("accBalance", "—");
    setText("accBalanceBig", "—");
    setText("accLogin", "—");
    setText("accCurrency", "USD");
  }
  setText("accLots", Number(state.config.lots || 0.1).toFixed(2) + " lots");
  setText("accMode", state.config.token ? "read + trade" : "read only");
}

function updateRiskUi() {
  const risk = state.risk;
  const cfg = (risk && risk.config) || state.config.risk;
  if (!cfg) return;
  const trades = risk ? risk.tradesToday : 0;
  const maxTrades = Math.max(1, Number(cfg.maxTradesPerDay || 1));
  const daily = risk ? risk.dailyPnl : 0;
  const maxLoss = Math.max(0, Number(cfg.maxDailyLoss || 0));
  const dd = risk && risk.peakEquity && state.lastEquity ? Math.max(0, risk.peakEquity - state.lastEquity) : 0;
  const maxDd = Math.max(0, Number(cfg.maxDrawdown || 0));
  setText("riskTrades", `${trades} / ${maxTrades}`);
  setText("riskDaily", formatMoney(daily, true));
  setText("riskDd", formatMoney(dd, false));
  setStyle("riskTradesFill", "width", Math.min(100, (trades / maxTrades) * 100).toFixed(1) + "%");
  setStyle("riskDailyFill", "width", maxLoss ? Math.min(100, (Math.max(0, -daily) / maxLoss) * 100).toFixed(1) + "%" : "0%");
  setStyle("riskDdFill", "width", maxDd ? Math.min(100, (dd / maxDd) * 100).toFixed(1) + "%" : "0%");
  let label = "standby";
  if (risk && risk.latched) label = "risk latch · " + risk.latchReason;
  else if (state.running) label = "active";
  setText("riskState", label);
}

function updateChartStats() {
  const n = state.ticks.length;
  if (!n) {
    setText("chartHigh", "—");
    setText("chartLow", "—");
    setText("chartRange", "—");
    setText("tickRate", "—");
    return;
  }
  const recent = state.ticks.slice(-260).map((t) => t[1]);
  const hi = Math.max(...recent);
  const lo = Math.min(...recent);
  setText("chartHigh", hi.toFixed(3));
  setText("chartLow", lo.toFixed(3));
  setText("chartRange", (hi - lo).toFixed(3));
  if (n > 1) {
    const start = Math.max(0, n - 20);
    const span = state.ticks[n - 1][0] - state.ticks[start][0];
    const count = n - 1 - start;
    setText("tickRate", span > 0 ? (count / span).toFixed(2) + " /s" : "—");
  } else {
    setText("tickRate", "—");
  }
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
    setText("sinceNum", cd.ticksSinceSpike.toLocaleString());
    setStyle("ringFg", "strokeDashoffset", String(RING_LEN * (1 - progress)));
    setPhasePill(cd.phase);
    setText("expLeft", Math.round(cd.expectedRemaining).toLocaleString());
    setText("p25", (cd.pNext25 * 100).toFixed(1) + "%");
    setText("p50", (cd.pNext50 * 100).toFixed(1) + "%");
    setText("spikesSeen", String(cd.spikeCount));
    setText("meanInt", String(Math.round(cd.meanInterval)));
    setText("modelSamples", String(cd.modelSamples));
    setText("ringSub", `next 25 ticks · ${(cd.pNext25 * 100).toFixed(0)}%`);
  } else {
    setText("sinceNum", "0");
    setStyle("ringFg", "strokeDashoffset", String(RING_LEN));
    setText("expLeft", "—");
    setText("p25", "—");
    setText("p50", "—");
    setText("spikesSeen", "0");
    setText("meanInt", "—");
    setText("modelSamples", "0");
    setText("ringSub", "awaiting model");
    setPhasePill("standby");
  }

  const sig = state.lastSignal;
  const label = ACTION_LABEL[sig.action] || sig.action || "hold";
  const side = sig.side && sig.side !== "flat" ? ` · ${sig.side}` : "";
  setText("signalText", sig.phase === "standby" ? "standby" : label + side);
  setText("signalReason", sig.reason || "—");
  setSideTag(sig.side);
  const card = $("signalCard");
  if (card) {
    card.dataset.side = sig.side || "flat";
    card.dataset.action = sig.action || "hold";
  }
  updatePhaseRail(sig.phase);

  if (state.ticks.length) {
    const last = state.ticks[state.ticks.length - 1][1];
    setText("lastPrice", String(last));
    setText("bufLen", String(state.ticks.length));
  }
  updateChartStats();

  let mem = [];
  try {
    mem = spec ? loadMemory(spec.key) : [];
  } catch {}
  setText("memSamples", String(mem.length));
  setText("memMean", mem.length ? String(Math.round(mem.reduce((a, b) => a + b, 0) / mem.length)) : "—");

  updateAccountUi();
  updateRiskUi();

  const botState = state.running ? "running" : state.connecting ? "connecting" : "stopped";
  const botEl = $("sideBotState");
  if (botEl) {
    botEl.textContent = botState;
    botEl.className = state.running ? "state-live" : "";
  }
  setText("sidePhase", cd ? cd.phase : "standby");
  setText("sideSpikes", cd ? String(cd.spikeCount) : "0");
  setText("sessionClock", new Date().toISOString().slice(11, 19) + " UTC");
}

function drawChart() {
  const canvas = $("tickChart");
  if (!canvas) return;
  const ctx = canvas.getContext("2d");
  const W = canvas.width;
  const H = canvas.height;
  ctx.clearRect(0, 0, W, H);

  const padL = 72;
  const padR = 48;
  const padT = 30;
  const padB = 46;
  const ticks = state.ticks.slice(-260);
  const gridColor = "rgba(148,163,184,.09)";
  const labelColor = "rgba(126,147,173,.9)";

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
    ctx.font = "18px 'Avenir Next', 'Segoe UI', system-ui, sans-serif";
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

  ctx.font = "13px 'SFMono-Regular', Consolas, monospace";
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

  ctx.textAlign = "center";
  ctx.textBaseline = "top";
  for (let i = 0; i <= 4; i++) {
    const idx = Math.round((i / 4) * (ticks.length - 1));
    const gx = x(idx);
    ctx.strokeStyle = "rgba(148,163,184,.05)";
    ctx.beginPath();
    ctx.moveTo(gx, padT);
    ctx.lineTo(gx, H - padB);
    ctx.stroke();
    const ep = Number(ticks[idx][0]);
    if (Number.isFinite(ep) && ep > 0) {
      ctx.fillStyle = labelColor;
      const d = new Date(ep * 1000);
      const hh = String(d.getHours()).padStart(2, "0");
      const mm = String(d.getMinutes()).padStart(2, "0");
      const ss = String(d.getSeconds()).padStart(2, "0");
      ctx.fillText(`${hh}:${mm}:${ss}`, gx, H - padB + 12);
    }
  }

  const grad = ctx.createLinearGradient(0, padT, 0, H - padB);
  grad.addColorStop(0, "rgba(77,159,255,.24)");
  grad.addColorStop(1, "rgba(77,159,255,0)");
  ctx.beginPath();
  ctx.moveTo(x(0), y(prices[0]));
  for (let i = 1; i < prices.length; i++) ctx.lineTo(x(i), y(prices[i]));
  ctx.strokeStyle = "#4d9fff";
  ctx.lineWidth = 2.4;
  ctx.lineJoin = "round";
  ctx.lineCap = "round";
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
    ctx.strokeStyle = up ? "rgba(22,199,132,.35)" : "rgba(234,57,67,.35)";
    ctx.lineWidth = 1.2;
    ctx.setLineDash([4, 6]);
    ctx.beginPath();
    ctx.moveTo(px, padT);
    ctx.lineTo(px, H - padB);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.fillStyle = up ? "#16c784" : "#ea3943";
    ctx.beginPath();
    if (up) {
      ctx.moveTo(px, py - 7);
      ctx.lineTo(px - 8, py - 21);
      ctx.lineTo(px + 8, py - 21);
    } else {
      ctx.moveTo(px, py + 7);
      ctx.lineTo(px - 8, py + 21);
      ctx.lineTo(px + 8, py + 21);
    }
    ctx.closePath();
    ctx.fill();
  }

  const last = prices[prices.length - 1];
  const lastX = x(prices.length - 1);
  const lastY = y(last);
  ctx.fillStyle = "rgba(240,185,11,.16)";
  ctx.beginPath();
  ctx.arc(lastX, lastY, 10, 0, Math.PI * 2);
  ctx.fill();
  ctx.fillStyle = "#f0b90b";
  ctx.beginPath();
  ctx.arc(lastX, lastY, 4, 0, Math.PI * 2);
  ctx.fill();

  const tag = last.toFixed(3);
  ctx.font = "13px 'SFMono-Regular', Consolas, monospace";
  let tw = 60;
  try {
    const measured = ctx.measureText ? ctx.measureText(tag) : null;
    if (measured && Number.isFinite(measured.width)) tw = measured.width;
  } catch {}
  const bx = Math.min(lastX + 10, W - padR - tw - 16);
  const by = Math.max(padT + 4, Math.min(lastY - 14, H - padB - 24));
  ctx.fillStyle = "rgba(13,22,36,.94)";
  ctx.fillRect(bx, by, tw + 14, 22);
  ctx.strokeStyle = "rgba(240,185,11,.5)";
  ctx.lineWidth = 1;
  if (ctx.strokeRect) ctx.strokeRect(bx, by, tw + 14, 22);
  ctx.fillStyle = "#f5e6b8";
  ctx.textAlign = "left";
  ctx.textBaseline = "middle";
  ctx.fillText(tag, bx + 7, by + 11);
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
  const logKey = `${sig.phase}|${sig.action}|${sig.side}|${sig.reason}`;
  if (sig.action === "close_all") {
    if (logKey !== state._logSig) logMsg(`${sig.phase}: ${sig.reason}`, "action");
  } else if (sig.action === "open_spike" || sig.action === "open_drift") {
    const kind = sig.action === "open_spike" ? "spike" : "action";
    if (logKey !== state._logSig) {
      logMsg(`${sig.phase}: ${sig.action.replace("_", " ")} ${sig.side} — ${sig.reason}`, kind);
    }
    maybeTrade(sig);
  }
  state._logSig = logKey;
  renderLive();
  if (state.ticks.length % 3 === 0) drawChart();
}

function maybeTrade(sig) {
  const cfg = state.config;
  if (!cfg.token) {
    if (!state._warnedNoToken) {
      state._warnedNoToken = true;
      logMsg("No API token — signals only, orders disabled. Add one in EA setup.", "error");
    }
    return;
  }
  if (!state.client || !state.risk) return;
  const equity = Number((state.account && state.account.balance) || 0);
  state.lastEquity = equity;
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
  state.lastEquity = 0;
  state._logSig = "";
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
      if (state.risk && Number(acct.balance) > 0) {
        state.lastEquity = Number(acct.balance);
        state.risk.onEquity(state.lastEquity);
      }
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
  state._logSig = "";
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
  if (sel && !sel.options.length) {
    for (const s of BC.SYMBOLS) {
      const o = document.createElement("option");
      o.value = s.key;
      o.textContent = `${s.label} · ${s.kind} · mean ${s.meanInterval} ticks`;
      sel.appendChild(o);
    }
  }
  const c = state.config;
  if (sel) sel.value = c.symbol;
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

function renderSampleTrades(trades) {
  const body = $("btTradesBody");
  if (!body) return;
  while (body.children.length) body.removeChild(body.children[0]);
  if (!trades || !trades.length) {
    const tr = document.createElement("tr");
    tr.className = "empty-row";
    const td = document.createElement("td");
    td.setAttribute("colspan", "6");
    td.textContent = "No trades were taken in this sample.";
    tr.appendChild(td);
    body.appendChild(tr);
    return;
  }
  trades.forEach((t, i) => {
    const tr = document.createElement("tr");
    const cells = [
      { text: String(i + 1) },
      { text: (t.side || "").toUpperCase() },
      { text: String(t.openIndex) },
      { text: String(t.closeIndex) },
      { text: formatMoney(t.pnl, true), cls: t.pnl >= 0 ? "pos" : "neg" },
      { text: String(t.reason || "") },
    ];
    for (const c of cells) {
      const td = document.createElement("td");
      td.textContent = c.text;
      if (c.cls) td.className = c.cls;
      tr.appendChild(td);
    }
    body.appendChild(tr);
  });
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
    const pnlEl = $("btPnl");
    if (pnlEl) pnlEl.className = "v " + (res.totalPnl >= 0 ? "good" : "bad");
    renderSampleTrades(res.sampleTrades);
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

function applyPreset(name) {
  const preset = PRESETS[name];
  if (!preset) return;
  const c = state.config;
  const merged = Object.assign({}, c.strategy, preset);
  $("cfgArm").value = merged.armPNext25;
  $("cfgEntry").value = merged.spikePNext25;
  $("cfgTimeout").value = merged.spikeTimeout;
  $("cfgCool").value = merged.cooldownTicks;
  $("cfgDrift").value = merged.driftMinProgress;
  $("cfgAttempts").value = merged.maxSpikeAttempts;
  toast(`${name.charAt(0).toUpperCase()}${name.slice(1)} preset loaded — save to apply`);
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
  const toggleToken = $("btnToggleToken");
  if (toggleToken) {
    toggleToken.addEventListener("click", () => {
      const input = $("cfgToken");
      if (!input) return;
      const reveal = input.type === "password";
      input.type = reveal ? "text" : "password";
      toggleToken.textContent = reveal ? "Hide" : "Show";
    });
  }
  document.querySelectorAll("[data-preset]").forEach((btn) => {
    btn.addEventListener("click", () => applyPreset(btn.getAttribute("data-preset")));
  });
  renderLive();
  drawChart();
  setInterval(() => {
    if (state.running) renderLive();
    setText("sessionClock", new Date().toISOString().slice(11, 19) + " UTC");
  }, 900);
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", () => {
      navigator.serviceWorker.register("./sw.js").catch(() => {});
    });
  }
}

init();

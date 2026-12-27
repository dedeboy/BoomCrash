"use strict";

const $ = (id) => document.getElementById(id);
const CFG_KEY = "bc_config";
const MEM_KEY = "bc_memory";
const LOG_KEY = "bc_journal";

const state = {
  running: false,
  client: null,
  spec: null,
  detector: null,
  model: null,
  strategy: null,
  risk: null,
  ticks: [],
  spikes: [],
  lastSignal: { phase: "standby", action: "hold", side: "flat", reason: "—" },
  config: loadConfig(),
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
  localStorage.setItem(CFG_KEY, JSON.stringify(state.config));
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
  localStorage.setItem(MEM_KEY, JSON.stringify(all));
}

function logMsg(msg) {
  const el = $("logBox");
  const t = new Date().toLocaleTimeString();
  el.innerHTML = `<div><b>[${t}]</b> ${msg}</div>` + el.innerHTML.slice(0, 6000);
  try {
    const hist = JSON.parse(localStorage.getItem(LOG_KEY) || "[]");
    hist.unshift(`[${t}] ${msg}`);
    localStorage.setItem(LOG_KEY, JSON.stringify(hist.slice(0, 60)));
  } catch {}
}

function setConn(on, text) {
  $("connDot").className = "dot" + (on ? " on" : "");
  $("connText").textContent = text;
}

function setSideTag(side) {
  const el = $("sideTag");
  el.className = "tag " + (side === "buy" ? "buy" : side === "sell" ? "sell" : "flat");
  el.textContent = (side || "flat").toUpperCase();
}

function renderLive() {
  const cd = state.model
    ? BC.buildCountdown(
        state.spec,
        state.model,
        state.detector ? state.detector.ticksSinceSpike : 0,
        state.detector ? state.detector.totalTicks : 0,
        state.detector ? state.detector.spikeCount : 0
      )
    : null;
  const survived = cd ? cd.ticksSinceSpike : 0;
  const progress = cd ? cd.progress : 0;
  $("sinceNum").textContent = survived.toLocaleString();
  $("ringFg").style.strokeDashoffset = String(660 - 660 * Math.min(1, progress));
  $("progBar").style.width = Math.round(progress * 100) + "%";
  if (cd) {
    const pill = $("phasePill");
    pill.textContent = cd.phase;
    pill.className = "phase " + cd.phase;
    $("expLeft").textContent = Math.round(cd.expectedRemaining).toLocaleString();
    $("p25").textContent = (cd.pNext25 * 100).toFixed(1) + "%";
    $("p50").textContent = (cd.pNext50 * 100).toFixed(1) + "%";
    $("spikesSeen").textContent = String(cd.spikeCount);
    $("meanInt").textContent = String(Math.round(cd.meanInterval));
    $("modelSamples").textContent = String(cd.modelSamples);
  }
  const sig = state.lastSignal;
  $("signalText").textContent = `${sig.phase} · ${sig.action}`;
  setSideTag(sig.side);
  if (state.ticks.length) {
    $("lastPrice").textContent = String(state.ticks[state.ticks.length - 1][1]);
    $("bufLen").textContent = String(state.ticks.length);
  }
  const mem = state.spec ? loadMemory(state.spec.key) : [];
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
  const ticks = state.ticks.slice(-260);
  if (ticks.length < 2) {
    ctx.fillStyle = "#7d92b8";
    ctx.font = "24px sans-serif";
    ctx.fillText("waiting for real ticks…", 24, H / 2);
    return;
  }
  const prices = ticks.map((t) => t[1]);
  const min = Math.min(...prices);
  const max = Math.max(...prices);
  const pad = 28;
  const span = Math.max(max - min, 1e-9);
  const x = (i) => pad + (i / (ticks.length - 1)) * (W - pad * 2);
  const y = (p) => H - pad - ((p - min) / span) * (H - pad * 2);
  const grad = ctx.createLinearGradient(0, 0, 0, H);
  grad.addColorStop(0, "rgba(53,194,255,.35)");
  grad.addColorStop(1, "rgba(53,194,255,0)");
  ctx.beginPath();
  ctx.moveTo(x(0), y(prices[0]));
  for (let i = 1; i < prices.length; i++) ctx.lineTo(x(i), y(prices[i]));
  ctx.strokeStyle = "#35c2ff";
  ctx.lineWidth = 3;
  ctx.stroke();
  ctx.lineTo(x(prices.length - 1), H - pad);
  ctx.lineTo(x(0), H - pad);
  ctx.closePath();
  ctx.fillStyle = grad;
  ctx.fill();
  const firstIdx = ticks[0][2] || 0;
  for (const s of state.spikes) {
    const i = s - 1 - firstIdx;
    if (i < 0 || i >= ticks.length) continue;
    const px = x(i);
    const py = y(prices[i]);
    const up = state.spec && state.spec.kind === "boom";
    ctx.fillStyle = up ? "#23d18b" : "#ff5d5d";
    ctx.beginPath();
    if (up) {
      ctx.moveTo(px, py - 6);
      ctx.lineTo(px - 9, py - 22);
      ctx.lineTo(px + 9, py - 22);
    } else {
      ctx.moveTo(px, py + 6);
      ctx.lineTo(px - 9, py + 22);
      ctx.lineTo(px + 9, py + 22);
    }
    ctx.closePath();
    ctx.fill();
  }
}

function onLiveTick(epoch, price) {
  const det = state.detector;
  const index = det.totalTicks + 1;
  const spiked = det.update(price);
  state.ticks.push([epoch, price, index]);
  if (state.ticks.length > 800) state.ticks.splice(0, state.ticks.length - 800);
  if (spiked) {
    state.spikes.push(index);
    if (state.spikes.length > 40) state.spikes.shift();
    const interval = det.ticksSinceSpike;
    state.model.addInterval(interval);
    saveMemory(state.spec.key, state.model.intervals);
    const sig = state.strategy.onSpike();
    state.lastSignal = sig;
    logMsg(`<b>spike!</b> interval=${interval} ticks — ${sig.reason}`);
    renderLive();
    return;
  }
  const cd = BC.buildCountdown(state.spec, state.model, det.ticksSinceSpike, det.totalTicks, det.spikeCount);
  const sig = state.strategy.onCountdown(cd);
  if (sig.action !== "hold") {
    if (sig.action === "close_all") {
      logMsg(`${sig.phase}: ${sig.reason}`);
    } else if (sig.action === "open_spike" || sig.action === "open_drift") {
      logMsg(`${sig.phase}: <b>${sig.action}</b> ${sig.side.toUpperCase()} — ${sig.reason}`);
      maybeTrade(sig);
    }
    state.lastSignal = sig;
  }
  renderLive();
  if (state.ticks.length % 3 === 0) drawChart();
}

function maybeTrade(sig) {
  const cfg = state.config;
  if (!cfg.token) return;
  const [ok] = state.risk.checkOpen(cfg.lots, 0, 0, Date.now() / 1000);
  if (!ok) {
    logMsg("risk guardian blocked the entry");
    return;
  }
  state.client
    .openContract(state.spec.key, sig.side, cfg.lots)
    .then((data) => {
      state.risk.registerOpen(Date.now() / 1000);
      logMsg(`order sent: ${sig.side} ${cfg.lots} lots (contract ${data.contract_id || "?"})`);
    })
    .catch((e) => logMsg("order error: " + e.message));
}

async function startAgent() {
  if (state.running) return;
  const cfg = state.config;
  state.spec = BC.resolveSymbol(cfg.symbol);
  state.detector = new BC.SpikeDetector(state.spec);
  state.model = new BC.IntervalModel(state.spec);
  state.model.addIntervals(loadMemory(state.spec.key));
  state.strategy = new BC.PreSpikeStrategy(state.spec, cfg.strategy);
  state.risk = new BC.RiskGuardian(cfg.risk);
  state.ticks = [];
  state.spikes = [];
  state.client = new DerivClient();
  try {
    await state.client.connect();
    setConn(true, "connecting…");
    if (cfg.token) {
      const acct = await state.client.authorize(cfg.token);
      logMsg(`authorized as <b>${acct.loginid || "account"}</b> · balance ${acct.balance ?? "?"}`);
    } else {
      logMsg("no API token — live ticks only, orders disabled (add token in Setup)");
    }
    await state.client.subscribeTicks(state.spec.key, (tick) => {
      onLiveTick(Number(tick.epoch), Number(tick.quote));
    });
    state.running = true;
    $("btnStart").disabled = true;
    $("btnStop").disabled = false;
    setConn(true, "live");
    $("symPill").textContent = state.spec.key;
    $("symPill").className = "pill " + state.spec.kind;
    logMsg(`agent running on <b>${state.spec.key}</b> — real Deriv ticks`);
  } catch (e) {
    setConn(false, "offline");
    logMsg("failed to connect: " + e.message);
  }
}

function stopAgent() {
  state.running = false;
  if (state.client) {
    state.client.close();
    state.client = null;
  }
  $("btnStart").disabled = false;
  $("btnStop").disabled = true;
  setConn(false, "offline");
  logMsg("agent stopped");
}

function bindTabs() {
  document.querySelectorAll("nav button").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("nav button").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const view = btn.getAttribute("data-view");
      document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
      $("view-" + view).classList.add("active");
      if (view === "chart") drawChart();
      if (view === "setup") fillSetup();
    });
  });
}

function fillSetup() {
  const sel = $("cfgSymbol");
  if (!sel.options.length) {
    for (const s of BC.SYMBOLS) {
      const o = document.createElement("option");
      o.value = s.key;
      o.textContent = `${s.label} · ${s.kind} · spike every ~${s.meanInterval} ticks`;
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
  c.lots = Number($("cfgLots").value || 0.1);
  c.sl = Number($("cfgSL").value || 0);
  c.tp = Number($("cfgTP").value || 0);
  c.strategy.armPNext25 = Number($("cfgArm").value);
  c.strategy.spikePNext25 = Number($("cfgEntry").value);
  c.strategy.spikeTimeout = Number($("cfgTimeout").value);
  c.strategy.cooldownTicks = Number($("cfgCool").value);
  c.strategy.driftMinProgress = Number($("cfgDrift").value);
  c.strategy.maxSpikeAttempts = Number($("cfgAttempts").value);
  c.risk.maxLots = Number($("cfgMaxLots").value);
  c.risk.maxTradesPerDay = Number($("cfgMaxTrades").value);
  c.risk.maxDailyLoss = Number($("cfgMaxLoss").value);
  c.risk.maxDrawdown = Number($("cfgMaxDd").value);
  saveConfig();
  $("symPill").textContent = c.symbol;
  logMsg("settings saved");
  renderLive();
}

async function runBacktest() {
  const btn = $("btnBacktest");
  btn.disabled = true;
  let client = null;
  try {
    const spec = BC.resolveSymbol(state.config.symbol);
    logMsg(`downloading ${$("btCount").value} real ticks for ${spec.key}…`);
    client = new DerivClient();
    await client.connect();
    const rows = await client.history(spec.key, Number($("btCount").value));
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
      if (ints.length) {
        const merged = loadMemory(spec.key).concat(ints);
        saveMemory(spec.key, merged);
      }
    }
    logMsg(`backtest done: ${res.spikes} spikes, ${res.trades} trades, P/L ${res.totalPnl}`);
  } catch (e) {
    logMsg("backtest failed: " + (e && e.message ? e.message : e));
  } finally {
    if (client) client.close();
    btn.disabled = false;
  }
}

function init() {
  bindTabs();
  fillSetup();
  $("symPill").textContent = state.config.symbol;
  try {
    const spec = BC.resolveSymbol(state.config.symbol);
    $("symPill").className = "pill " + spec.kind;
    state.spec = spec;
  } catch {}
  $("btnStart").addEventListener("click", startAgent);
  $("btnStop").addEventListener("click", stopAgent);
  $("btnSave").addEventListener("click", saveSetup);
  $("btnBacktest").addEventListener("click", runBacktest);
  $("btnForget").addEventListener("click", () => {
    saveMemory(state.config.symbol, []);
    if (state.model) state.model.intervals = [];
    logMsg("cleared learned intervals for " + state.config.symbol);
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

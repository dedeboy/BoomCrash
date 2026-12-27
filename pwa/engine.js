"use strict";
/* Boom/Crash spike engine (browser edition).
   Real Deriv market data. No simulation: ticks come from Deriv WebSocket. */

const SYMBOLS = [
  { key: "BOOM300", label: "Boom 300", kind: "boom", meanInterval: 300, derivCode: "BOOM300" },
  { key: "BOOM500", label: "Boom 500", kind: "boom", meanInterval: 500, derivCode: "BOOM500" },
  { key: "BOOM600", label: "Boom 600", kind: "boom", meanInterval: 600, derivCode: "BOOM600" },
  { key: "BOOM1000", label: "Boom 1000", kind: "boom", meanInterval: 1000, derivCode: "BOOM1000" },
  { key: "CRASH300", label: "Crash 300", kind: "crash", meanInterval: 300, derivCode: "CRASH300" },
  { key: "CRASH500", label: "Crash 500", kind: "crash", meanInterval: 500, derivCode: "CRASH500" },
  { key: "CRASH600", label: "Crash 600", kind: "crash", meanInterval: 600, derivCode: "CRASH600" },
  { key: "CRASH1000", label: "Crash 1000", kind: "crash", meanInterval: 1000, derivCode: "CRASH1000" },
];

function resolveSymbol(name) {
  let raw = String(name || "").toUpperCase().replace(/[\s_-]/g, "");
  raw = raw.replace(/INDEX$/, "");
  const hit = SYMBOLS.find(
    (s) => s.key === raw || s.derivCode === raw || s.label.toUpperCase().replace(/\s/g, "") === raw
  );
  if (!hit) throw new Error("unknown symbol: " + name);
  return hit;
}

class SpikeDetector {
  constructor(spec, sigma = 6.0, lookback = 200) {
    this.spec = spec;
    this.sigma = sigma;
    this.lookback = lookback;
    this.deltas = [];
    this.lastPrice = null;
    this.ticksSinceSpike = 0;
    this.totalTicks = 0;
    this.spikeCount = 0;
    this.lastSpikeIndex = 0;
    this._index = 0;
    this.spikeDir = spec.kind === "boom" ? 1 : -1;
  }
  scale() {
    if (this.deltas.length < 10) return 0;
    const sorted = [...this.deltas].sort((a, b) => a - b);
    const med = sorted[Math.floor(sorted.length / 2)];
    const devs = this.deltas.map((d) => Math.abs(d - med)).sort((a, b) => a - b);
    const mad = devs[Math.floor(devs.length / 2)];
    return Math.max(mad * 1.4826, 1e-12);
  }
  update(price) {
    this._index += 1;
    this.totalTicks += 1;
    this.ticksSinceSpike += 1;
    if (this.lastPrice === null) {
      this.lastPrice = price;
      return false;
    }
    const delta = price - this.lastPrice;
    this.lastPrice = price;
    this.deltas.push(delta);
    if (this.deltas.length > this.lookback) this.deltas.splice(0, this.deltas.length - this.lookback);
    if (this.deltas.length < 10) return false;
    const thr = this.sigma * this.scale();
    const isSpike = this.spikeDir > 0 ? delta >= thr : -delta >= thr;
    if (isSpike) {
      this.spikeCount += 1;
      this.lastSpikeIndex = this._index;
      this.ticksSinceSpike = 0;
      return true;
    }
    return false;
  }
}

class IntervalModel {
  constructor(spec) {
    this.spec = spec;
    this.intervals = [];
    this.minSamples = 12;
    this.warmupQ = 0.25;
    this.dueQ = 0.6;
    this.overdueQ = 0.85;
    this._sortedCache = null;
    this._prefixCache = null;
  }
  get mean() {
    if (this.intervals.length >= this.minSamples) {
      return this.intervals.reduce((a, b) => a + b, 0) / this.intervals.length;
    }
    return this.spec.meanInterval;
  }
  addInterval(n) {
    if (n > 0) {
      this.intervals.push(Math.floor(n));
      this._sortedCache = null;
      this._prefixCache = null;
    }
  }
  addIntervals(list) {
    for (const v of list) this.addInterval(v);
  }
  sorted() {
    if (!this._sortedCache) this._sortedCache = [...this.intervals].sort((a, b) => a - b);
    return this._sortedCache;
  }
  prefix() {
    if (!this._prefixCache) {
      const s = this.sorted();
      const pref = [0];
      let acc = 0;
      for (const v of s) {
        acc += v;
        pref.push(acc);
      }
      this._prefixCache = pref;
    }
    return this._prefixCache;
  }
  bisectRight(n) {
    const s = this.sorted();
    let lo = 0;
    let hi = s.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (s[mid] <= n) lo = mid + 1;
      else hi = mid;
    }
    return lo;
  }
  quantile(q) {
    if (this.intervals.length < this.minSamples) {
      const p = 1 / Math.max(this.spec.meanInterval, 1);
      return Math.log(Math.max(1 - q, 1e-12)) / Math.log(Math.max(1 - p, 1e-12));
    }
    const s = this.sorted();
    const pos = q * (s.length - 1);
    const lo = Math.floor(pos);
    const hi = Math.min(lo + 1, s.length - 1);
    const frac = pos - lo;
    return s[lo] * (1 - frac) + s[hi] * frac;
  }
  survival(n) {
    if (n <= 0) return 1;
    if (this.intervals.length < this.minSamples) {
      const p = 1 / Math.max(this.spec.meanInterval, 1);
      return Math.pow(1 - p, n);
    }
    const total = this.intervals.length;
    return (total - this.bisectRight(n)) / total;
  }
  hazard(n) {
    const s = this.survival(n);
    return s <= 0 ? 1 : 1 - this.survival(n + 1) / s;
  }
  probWithin(survived, k) {
    if (k <= 0) return 0;
    const s = this.survival(survived);
    return s <= 0 ? 1 : 1 - this.survival(survived + k) / s;
  }
  expectedRemaining(survived) {
    if (this.intervals.length < this.minSamples) return this.spec.meanInterval;
    const total = this.intervals.length;
    const over = total - this.bisectRight(survived);
    if (over <= 0) return 0;
    const pref = this.prefix();
    const tail = pref[total] - pref[total - over];
    return tail / over - survived;
  }
  phase(survived) {
    if (this.intervals.length < this.minSamples) {
      const ratio = survived / Math.max(this.spec.meanInterval, 1);
      if (ratio < 0.25) return "warmup";
      if (ratio < 0.6) return "normal";
      if (ratio < 0.85) return "due";
      return "overdue";
    }
    if (survived < this.quantile(this.warmupQ)) return "warmup";
    if (survived < this.quantile(this.dueQ)) return "normal";
    if (survived < this.quantile(this.overdueQ)) return "due";
    return "overdue";
  }
}

function buildCountdown(spec, model, survived, totalTicks, spikeCount) {
  const n = Math.max(0, survived);
  return {
    symbol: spec.key,
    kind: spec.kind,
    ticksSinceSpike: n,
    totalTicks,
    spikeCount,
    meanInterval: Number(model.mean.toFixed(2)),
    modelSamples: model.intervals.length,
    expectedRemaining: Number(model.expectedRemaining(n).toFixed(1)),
    pNext10: Number(model.probWithin(n, 10).toFixed(4)),
    pNext25: Number(model.probWithin(n, 25).toFixed(4)),
    pNext50: Number(model.probWithin(n, 50).toFixed(4)),
    phase: model.phase(n),
    hazardNow: Number(model.hazard(n).toFixed(6)),
    progress: Number(Math.min(1, n / Math.max(model.mean, 1)).toFixed(4)),
  };
}

const DEFAULT_STRATEGY = {
  armAtDue: true,
  armPNext25: 0.35,
  spikeEntryOverdue: true,
  spikePNext25: 0.5,
  spikeTimeout: 60,
  maxSpikeAttempts: 1,
  allowDrift: true,
  driftMinProgress: 0.15,
  cooldownTicks: 20,
};

class PreSpikeStrategy {
  constructor(spec, config) {
    this.spec = spec;
    this.config = Object.assign({}, DEFAULT_STRATEGY, config || {});
    this.phase = "drift";
    this.spikeTicks = 0;
    this.coolTicks = 0;
    this.attempts = 0;
    this.driftSide = spec.kind === "boom" ? "sell" : "buy";
    this.spikeSide = spec.kind === "boom" ? "buy" : "sell";
  }
  hot(cd) {
    if (this.config.armAtDue && (cd.phase === "due" || cd.phase === "overdue")) {
      return [true, "phase=" + cd.phase];
    }
    if (cd.pNext25 >= this.config.armPNext25) {
      return [true, "p_next_25=" + cd.pNext25.toFixed(2)];
    }
    return [false, ""];
  }
  spikeReady(cd) {
    if (this.config.spikeEntryOverdue && cd.phase === "overdue") return true;
    return cd.pNext25 >= this.config.spikePNext25;
  }
  onCountdown(cd) {
    const cfg = this.config;
    if (this.phase === "cool") {
      this.coolTicks += 1;
      if (this.coolTicks >= cfg.cooldownTicks) {
        this.phase = "drift";
        this.coolTicks = 0;
      }
      return { phase: "cool", action: "hold", side: "flat", reason: "cooldown after spike cycle" };
    }
    if (this.phase === "spike") {
      this.spikeTicks += 1;
      if (this.spikeTicks >= cfg.spikeTimeout) {
        this.phase = "cool";
        this.coolTicks = 0;
        this.spikeTicks = 0;
        return {
          phase: "cool",
          action: "close_all",
          side: "flat",
          reason: "spike did not arrive within " + cfg.spikeTimeout + " ticks",
        };
      }
      return { phase: "spike", action: "hold", side: this.spikeSide, reason: "holding spike-direction position" };
    }
    const [hot, why] = this.hot(cd);
    if (this.phase === "armed") {
      if (!hot) {
        this.phase = "drift";
        this.attempts = 0;
        return { phase: "drift", action: "close_all", side: "flat", reason: "hazard eased, stand down" };
      }
      if (this.spikeReady(cd) && this.attempts < Math.max(1, cfg.maxSpikeAttempts)) {
        this.phase = "spike";
        this.spikeTicks = 0;
        this.attempts += 1;
        return { phase: "spike", action: "open_spike", side: this.spikeSide, reason: "spike entry: " + why };
      }
      return { phase: "armed", action: "hold", side: "flat", reason: "armed: " + why };
    }
    if (hot) {
      if (this.attempts < Math.max(1, cfg.maxSpikeAttempts)) {
        this.phase = "armed";
        return { phase: "armed", action: "close_all", side: "flat", reason: "pre-spike arming: " + why };
      }
      return {
        phase: this.phase,
        action: "hold",
        side: "flat",
        reason: "flat, spike attempt already used this cycle",
      };
    }
    if (!cfg.allowDrift || cd.progress < cfg.driftMinProgress) {
      return { phase: "drift", action: "hold", side: "flat", reason: "drift window not open" };
    }
    return { phase: "drift", action: "open_drift", side: this.driftSide, reason: "riding small-tick drift" };
  }
  onSpike() {
    this.phase = "cool";
    this.coolTicks = 0;
    this.spikeTicks = 0;
    this.attempts = 0;
    return { phase: "cool", action: "close_all", side: "flat", reason: "spike fired" };
  }
}

const DEFAULT_RISK = {
  maxOpenPositions: 1,
  maxLots: 0.2,
  maxDailyLoss: 200,
  maxDrawdown: 300,
  maxTradesPerDay: 40,
  minSecondsBetweenTrades: 5,
};

class RiskGuardian {
  constructor(config) {
    this.config = Object.assign({}, DEFAULT_RISK, config || {});
    this.dailyPnl = 0;
    this.peakEquity = 0;
    this.tradesToday = 0;
    this.lastTradeEpoch = -Infinity;
    this.latched = false;
    this.latchReason = "";
  }
  checkOpen(lots, openPositions, equity, epoch) {
    if (this.latched) return [false, "risk latch: " + this.latchReason];
    if (openPositions >= this.config.maxOpenPositions) return [false, "max open positions reached"];
    if (lots > this.config.maxLots) return [false, "lots " + lots + " > max " + this.config.maxLots];
    if (this.tradesToday >= this.config.maxTradesPerDay) return [false, "daily trade count limit"];
    if (epoch - this.lastTradeEpoch < this.config.minSecondsBetweenTrades) return [false, "trade rate limit"];
    if (this.dailyPnl <= -Math.abs(this.config.maxDailyLoss)) {
      this.latched = true;
      this.latchReason = "daily loss limit";
      return [false, this.latchReason];
    }
    if (this.peakEquity && equity > 0 && this.peakEquity - equity >= Math.abs(this.config.maxDrawdown)) {
      this.latched = true;
      this.latchReason = "drawdown limit";
      return [false, this.latchReason];
    }
    return [true, "ok"];
  }
  registerOpen(epoch) {
    this.lastTradeEpoch = epoch;
    this.tradesToday += 1;
  }
  registerClose(pnl) {
    this.dailyPnl += pnl;
  }
  onEquity(equity) {
    if (equity > this.peakEquity) this.peakEquity = equity;
  }
}

function runBacktest(spec, ticks, options) {
  const opts = options || {};
  const detector = new SpikeDetector(spec);
  const model = new IntervalModel(spec);
  if (opts.intervals) model.addIntervals(opts.intervals);
  const events = [];
  const intervals = [];
  const rows = [];
  let prevSpikeIndex = 0;
  for (let i = 0; i < ticks.length; i++) {
    const t = ticks[i];
    rows.push({ index: i + 1, epoch: t[0], price: t[1] });
    const spiked = detector.update(t[1]);
    if (spiked) {
      const interval = prevSpikeIndex ? i + 1 - prevSpikeIndex : 0;
      if (interval > 0) intervals.push(interval);
      events.push({ index: i + 1, interval });
      prevSpikeIndex = i + 1;
    }
  }
  const spikeAt = new Set(events.map((e) => e.index));
  const eventByIndex = new Map(events.map((e) => [e.index, e]));
  const strategy = new PreSpikeStrategy(spec, opts.strategy);
  const lots = opts.lots || 0.1;
  const pointValue = opts.pointValue || 100;
  let pos = null;
  const trades = [];
  let equity = 0;
  let peak = 0;
  let maxDd = 0;
  let lastSpike = 0;
  let spikesSeen = 0;
  const closePos = (idx, price, reason) => {
    if (!pos) return;
    const sign = pos.side === "buy" ? 1 : -1;
    pos.pnl = sign * (price - pos.openPrice) * pos.lots * pointValue;
    pos.closePrice = price;
    pos.closeIndex = idx;
    pos.reason = reason;
    equity += pos.pnl;
    trades.push(pos);
    pos = null;
  };
  for (const t of rows) {
    if (spikeAt.has(t.index)) {
      const ev = eventByIndex.get(t.index);
      if (ev && ev.interval > 0) model.addInterval(ev.interval);
      const spikeSide = spec.kind === "boom" ? "buy" : "sell";
      if (pos && pos.side !== spikeSide) closePos(t.index, t.price, "spike hit while in drift");
      else if (pos) closePos(t.index, t.price, "spike captured");
      if (lastSpike) {
        /* interval already recorded above */
      }
      lastSpike = t.index;
      spikesSeen += 1;
      strategy.onSpike();
      peak = Math.max(peak, equity);
      maxDd = Math.max(maxDd, peak - equity);
      continue;
    }
    const survived = t.index - lastSpike;
    const cd = buildCountdown(spec, model, survived, t.index, spikesSeen);
    const sig = strategy.onCountdown(cd);
    if (sig.action === "close_all") closePos(t.index, t.price, sig.reason);
    else if (sig.action === "open_drift" && !pos) {
      pos = { side: sig.side, lots, openPrice: t.price, openIndex: t.index };
    } else if (sig.action === "open_spike") {
      if (!pos) pos = { side: sig.side, lots, openPrice: t.price, openIndex: t.index };
      else if (pos.side !== sig.side) {
        closePos(t.index, t.price, "flip to spike side");
        pos = { side: sig.side, lots, openPrice: t.price, openIndex: t.index };
      }
    }
    peak = Math.max(peak, equity);
    maxDd = Math.max(maxDd, peak - equity);
  }
  if (pos && rows.length) closePos(rows[rows.length - 1].index, rows[rows.length - 1].price, "end of data");
  const wins = trades.filter((t) => t.pnl > 0).length;
  const losses = trades.filter((t) => t.pnl <= 0).length;
  const total = trades.reduce((a, t) => a + t.pnl, 0);
  const srt = intervals.length ? [...intervals].sort((a, b) => a - b) : [spec.meanInterval];
  return {
    symbol: spec.key,
    ticks: rows.length,
    spikes: events.length,
    meanInterval: Number(model.mean.toFixed(2)),
    trades: trades.length,
    wins,
    losses,
    winRate: trades.length ? wins / trades.length : 0,
    totalPnl: Number(total.toFixed(2)),
    avgPnl: trades.length ? Number((total / trades.length).toFixed(2)) : 0,
    maxDrawdown: Number(maxDd.toFixed(2)),
    intervalP50: srt[Math.floor(srt.length / 2)],
    intervalP90: srt[Math.floor(0.9 * (srt.length - 1))],
    sampleTrades: trades.slice(0, 8).map((t) => ({
      openIndex: t.openIndex,
      closeIndex: t.closeIndex,
      side: t.side,
      pnl: Number(t.pnl.toFixed(2)),
      reason: t.reason,
    })),
    events,
  };
}

const BC = {
  SYMBOLS,
  resolveSymbol,
  SpikeDetector,
  IntervalModel,
  PreSpikeStrategy,
  RiskGuardian,
  buildCountdown,
  runBacktest,
  DEFAULT_STRATEGY,
  DEFAULT_RISK,
};

if (typeof window !== "undefined") window.BC = BC;
if (typeof module !== "undefined") module.exports = BC;

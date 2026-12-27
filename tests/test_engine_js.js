const assert = require("assert");
const BC = require("../pwa/engine.js");

function ticks(n, spikesAt, dir) {
  const spikeSet = new Set(spikesAt);
  const out = [];
  let price = 8000;
  for (let i = 1; i <= n; i++) {
    if (spikeSet.has(i)) price += 8 * (dir === "crash" ? -1 : 1);
    else price += 0.02 * (dir === "crash" ? 1 : -1);
    out.push([1700000000 + i, price, i]);
  }
  return out;
}

const boom = BC.resolveSymbol("BOOM1000");
assert.strictEqual(boom.kind, "boom");
assert.strictEqual(boom.spikeDir === undefined ? 1 : boom.spikeDir, 1);
assert.strictEqual(BC.resolveSymbol("crash 500 index").key, "CRASH500");

const det = new BC.SpikeDetector(boom);
let spikes = 0;
for (const [, p] of ticks(2000, [300, 900, 1500])) if (det.update(p)) spikes++;
assert.strictEqual(spikes, 3, "detector should find 3 spikes");

const model = new BC.IntervalModel(boom);
model.addIntervals([100, 200, 300, 400, 100, 200, 300, 400, 100, 200, 300, 400, 100, 200, 300, 400]);
assert.ok(Math.abs(model.expectedRemaining(0) - 250) < 1e-6, "mean excess 250");
assert.ok(Math.abs(model.expectedRemaining(250) - 100) < 1e-6, "residual 100");

const model2 = new BC.IntervalModel(boom);
model2.addIntervals([5, 8, 10, 12, 15, 5, 8, 10, 12, 15, 5, 8, 10, 12, 15, 5, 8, 10, 12, 15, 5, 8, 10, 12, 15, 5, 8, 10, 12, 15]);
assert.strictEqual(model2.phase(1), "warmup");
assert.strictEqual(model2.phase(9), "normal");
assert.strictEqual(model2.phase(13), "due");
assert.strictEqual(model2.phase(16), "overdue");

const cd = BC.buildCountdown(boom, model, 150, 400, 1);
assert.strictEqual(cd.symbol, "BOOM1000");
assert.ok(cd.pNext50 >= cd.pNext10);

const strat = new BC.PreSpikeStrategy(boom, { spikeTimeout: 10, cooldownTicks: 3 });
const cdEarly = BC.buildCountdown(boom, model, 50, 50, 0);
assert.strictEqual(strat.onCountdown(cdEarly).action, "open_drift");
const cdHot = BC.buildCountdown(boom, model, 390, 390, 0);
assert.strictEqual(strat.onCountdown(cdHot).action, "close_all");
assert.strictEqual(strat.onCountdown(cdHot).action, "open_spike");
assert.strictEqual(strat.onCountdown(cdHot).action, "hold");
assert.strictEqual(strat.onSpike().action, "close_all");
assert.strictEqual(strat.phase, "cool");

const risk = new BC.RiskGuardian({});
assert.strictEqual(risk.checkOpen(0.1, 0, 10000, 1)[0], true);
assert.strictEqual(risk.checkOpen(0.5, 0, 10000, 1)[0], false);

const res = BC.runBacktest(boom, ticks(1600, [400, 800, 1200]), {
  lots: 0.1,
  intervals: Array(20).fill(400),
});
assert.ok(res.spikes >= 3, "backtest sees spikes");
assert.ok(res.trades >= 1, "backtest trades");
assert.ok(res.sampleTrades.some((t) => t.reason === "spike captured"), "captures the spike");
assert.ok(!res.sampleTrades.some((t) => t.reason === "spike hit while in drift"), "no drift overrun");

console.log("engine.js: all assertions passed");

// --- Deriv client: subscribe response must resolve pending request AND feed ticks
global.BC = BC;
const { DerivClient } = require("../pwa/deriv.js");
const OriginalWebSocket = global.WebSocket;
let fakeWs = null;
class FakeWebSocket {
  constructor(url) {
    this.url = url;
    this.readyState = 0;
    this.sent = [];
    fakeWs = this;
  }
  send(data) {
    this.sent.push(JSON.parse(data));
  }
  close() {
    this.readyState = 3;
    if (this.onclose) this.onclose();
  }
}
global.WebSocket = FakeWebSocket;

(async () => {
  const client = new DerivClient("1089");
  const connected = client.connect();
  fakeWs.readyState = 1;
  if (fakeWs.onopen) fakeWs.onopen();
  await connected;

  const seen = [];
  const subscription = client.subscribeTicks("BOOM1000", (t) => seen.push(t));
  const req = fakeWs.sent[fakeWs.sent.length - 1];
  assert.strictEqual(req.ticks, "BOOM1000");
  assert.strictEqual(req.subscribe, 1);

  // Deriv replies to a tick subscription with a tick message carrying req_id
  if (fakeWs.onmessage) {
    fakeWs.onmessage({
      data: JSON.stringify({
        req_id: req.req_id,
        msg_type: "tick",
        echo_req: req,
        tick: { symbol: "BOOM1000", quote: 8012.5, epoch: 1700000001 },
      }),
    });
  }
  await subscription;
  assert.strictEqual(seen.length, 1, "tick callback should fire");
  assert.strictEqual(seen[0].quote, 8012.5);
  assert.strictEqual(client.pending.size, 0, "subscribe request should settle");
  client.close();
  global.WebSocket = OriginalWebSocket;
  console.log("deriv.js: subscribe/stream assertions passed");
})().catch((err) => {
  global.WebSocket = OriginalWebSocket;
  console.error(err);
  process.exit(1);
});

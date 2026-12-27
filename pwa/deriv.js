"use strict";
/* Deriv WebSocket client for the browser: real ticks, real history, real orders. */

class DerivClient {
  constructor(appId) {
    this.appId = appId || "1089";
    this.ws = null;
    this.reqId = 1;
    this.pending = new Map();
    this.streams = new Map();
    this.connected = false;
  }
  connect() {
    return new Promise((resolve, reject) => {
      const url = "wss://ws.derivws.com/websockets/v3?app_id=" + this.appId;
      const ws = new WebSocket(url);
      this.ws = ws;
      let settled = false;
      const timer = setTimeout(() => {
        if (settled) return;
        settled = true;
        try {
          ws.close();
        } catch {}
        reject(new Error("deriv connection timed out"));
      }, 15000);
      const settle = (fn) => {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        fn();
      };
      ws.onopen = () => {
        this.connected = true;
        settle(() => resolve());
      };
      ws.onerror = () => {
        this.connected = false;
        settle(() => reject(new Error("deriv connection failed")));
      };
      ws.onclose = () => {
        this.connected = false;
        clearTimeout(timer);
        for (const [, p] of this.pending) p.reject(new Error("connection closed"));
        this.pending.clear();
        if (!settled) {
          settled = true;
          reject(new Error("deriv connection closed"));
        }
      };
      ws.onmessage = (ev) => {
        let msg;
        try {
          msg = JSON.parse(ev.data);
        } catch {
          return;
        }
        const rid = msg.req_id;
        if (rid && this.pending.has(rid)) {
          const p = this.pending.get(rid);
          this.pending.delete(rid);
          if (msg.error) p.reject(new Error(msg.error.message || "deriv error"));
          else p.resolve(msg);
        }
        if (msg.echo_req && msg.echo_req.subscribe && msg.msg_type === "tick" && msg.tick) {
          const cb = this.streams.get(msg.tick.symbol);
          if (cb) cb(msg.tick);
        }
      };
    });
  }
  send(payload) {
    if (!this.ws || this.ws.readyState !== 1) return Promise.reject(new Error("not connected"));
    const reqId = this.reqId++;
    payload.req_id = reqId;
    return new Promise((resolve, reject) => {
      this.pending.set(reqId, { resolve, reject });
      this.ws.send(JSON.stringify(payload));
    });
  }
  async authorize(token) {
    const msg = await this.send({ authorize: token });
    return msg.authorize || {};
  }
  async history(symbolKey, count) {
    const spec = BC.resolveSymbol(symbolKey);
    const n = Math.max(1, Math.min(5000, count || 1000));
    const out = [];
    const seen = new Set();
    let end = "latest";
    while (out.length < n) {
      const need = n - out.length;
      let msg;
      try {
        msg = await this.send({
          ticks_history: spec.derivCode,
          count: need,
          end,
          style: "ticks",
        });
      } catch (e) {
        if (out.length) break;
        throw e;
      }
      const hist = msg.history || msg.ticks_history || {};
      const prices = hist.prices || [];
      const times = hist.times || [];
      if (!prices.length) break;
      const batch = [];
      for (let i = 0; i < prices.length; i++) {
        const t = Number(times[i] ?? 0);
        const p = Number(prices[i]);
        if (!Number.isFinite(p)) continue;
        const key = t + ":" + p;
        if (seen.has(key)) continue;
        seen.add(key);
        batch.push([t, p]);
      }
      if (!batch.length) break;
      out.unshift(...batch);
      const first = Number(times[0]);
      if (!Number.isFinite(first) || first <= 0) break;
      const nextEnd = String(Math.trunc(first) - 1);
      if (nextEnd === String(end)) break;
      end = nextEnd;
    }
    return out.slice(-n);
  }
  async subscribeTicks(symbolKey, onTick) {
    const spec = BC.resolveSymbol(symbolKey);
    this.streams.set(spec.derivCode, onTick);
    await this.send({ ticks: spec.derivCode, subscribe: 1 });
  }
  async account() {
    return this.send({ balance: 1, subscribe: 1 });
  }
  async openContract(symbolKey, side, amount) {
    const spec = BC.resolveSymbol(symbolKey);
    const contract = side === "buy" ? "CALL" : "PUT";
    const proposal = await this.send({
      proposal: 1,
      amount,
      basis: "stake",
      contract_type: contract,
      currency: "USD",
      symbol: spec.derivCode,
      duration: 5,
      duration_unit: "t",
    });
    const pid = proposal.proposal && proposal.proposal.id;
    if (!pid) throw new Error("no proposal id");
    const buy = await this.send({ buy: pid, price: proposal.proposal.ask_price });
    return buy.buy || {};
  }
  close() {
    if (this.ws) {
      try {
        this.ws.close();
      } catch {}
      this.ws = null;
    }
    this.connected = false;
  }
}

if (typeof window !== "undefined") window.DerivClient = DerivClient;
if (typeof module !== "undefined") module.exports = { DerivClient };

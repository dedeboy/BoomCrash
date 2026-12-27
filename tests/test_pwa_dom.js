const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');
const root = path.resolve(__dirname, '..');
const html = fs.readFileSync(path.join(root, 'pwa/index.html'), 'utf8');
const ids = [...html.matchAll(/id="([^"]+)"/g)].map((m) => m[1]);

class ClassList {
  constructor() { this.set = new Set(); }
  add(...c) { c.forEach((x) => this.set.add(x)); }
  remove(...c) { c.forEach((x) => this.set.delete(x)); }
  toggle(c, force) {
    if (force === undefined) force = !this.set.has(c);
    if (force) this.set.add(c); else this.set.delete(c);
    return force;
  }
  contains(c) { return this.set.has(c); }
}
class El {
  constructor(id, tag = 'div') {
    this.id = id; this.tagName = tag.toUpperCase(); this.textContent = '';
    this.className = ''; this.style = {}; this.dataset = {}; this.classList = new ClassList();
    this.children = []; this.listeners = {}; this.options = []; this.value = '';
    this.disabled = false; this.width = 700; this.height = 440;
  }
  appendChild(c) { this.children.push(c); c.parent = this; if (this.tagName === 'SELECT' && c.tagName === 'OPTION') this.options.push(c); return c; }
  prepend(c) { this.children.unshift(c); c.parent = this; return c; }
  removeChild(c) { this.children = this.children.filter((x) => x !== c); }
  remove() { if (this.parent) this.parent.removeChild(this); }
  get lastChild() { return this.children[this.children.length - 1]; }
  querySelector() { return null; }
  addEventListener(type, fn) { (this.listeners[type] = this.listeners[type] || []).push(fn); }
  setAttribute(k, v) { this[k] = v; }
  getAttribute(k) { return this[k]; }
  click() { return (this.listeners.click || []).reduce((p, fn) => p.then(() => fn({})), Promise.resolve()); }
  getContext() {
    const g = { addColorStop() {} };
    return new Proxy({}, {
      get: (t, k) => {
        if (k === 'createLinearGradient') return () => g;
        if (k in t) return t[k];
        return () => {};
      },
      set: (t, k, v) => { t[k] = v; return true; },
    });
  }
}

const elements = new Map();
ids.forEach((id) => elements.set(id, new El(id)));
elements.get('cfgSymbol').tagName = 'SELECT';
const navButtons = ['live', 'chart', 'test', 'setup'].map((v) => {
  const b = new El('nav-' + v, 'button');
  b['data-view'] = v; b.classList.add('active');
  return b;
});
const phaseSteps = ['drift', 'armed', 'spike', 'cool'].map((s) => {
  const el = new El('step-' + s); el.dataset.step = s; return el;
});
const views = ['live', 'chart', 'test', 'setup'].map((v) => elements.get('view-' + v));
views.forEach((v) => v.classList.add('view'));

const document = {
  getElementById: (id) => elements.get(id) || null,
  createElement: (tag) => new El('', tag),
  querySelectorAll: (sel) => {
    if (sel === 'nav button') return navButtons;
    if (sel === '.view') return views;
    if (sel === '#phaseRail .phase-step') return phaseSteps;
    return [];
  },
};

const store = new Map();
const localStorage = {
  getItem: (k) => (store.has(k) ? store.get(k) : null),
  setItem: (k, v) => store.set(k, String(v)),
};
const navigator = {};
const windowObj = { addEventListener() {} };

global.document = document;
global.localStorage = localStorage;
global.navigator = navigator;
global.window = windowObj;
global.setInterval = () => 0;
global.setTimeout = (fn) => 0;
global.clearTimeout = () => {};

const BC = require(path.join(root, 'pwa/engine.js'));
const { DerivClient } = require(path.join(root, 'pwa/deriv.js'));
global.BC = BC;
global.DerivClient = DerivClient;

const appCode = fs.readFileSync(path.join(root, 'pwa/app.js'), 'utf8');
vm.runInThisContext(appCode, { filename: 'app.js' });

(async () => {
  // init populated setup and live labels
  assert.strictEqual(elements.get('symTitle').textContent, 'Boom 1000');
  assert.strictEqual(elements.get('cfgSymbol').options.length, 8);
  assert.strictEqual(elements.get('symPill').textContent, 'BOOM1000');

  // save settings updates config and clamps values
  elements.get('cfgLots').value = '0.25';
  elements.get('cfgArm').value = '2';
  await elements.get('btnSave').click();
  const saved = JSON.parse(localStorage.getItem('bc_config'));
  assert.strictEqual(saved.lots, 0.25);
  assert.strictEqual(saved.strategy.armPNext25, 1);
  assert.strictEqual(elements.get('toast').textContent, 'EA settings saved');

  // tabs switch views
  await navButtons[3].click();
  assert.ok(views[3].classList.contains('active'));
  assert.ok(!views[0].classList.contains('active'));

  // Start with fake derivative stream and verify live interval learning
  class FakeClient {
    constructor() { this.cb = null; this.closed = false; FakeClient.last = this; }
    async connect() { return true; }
    async authorize() { return { loginid: 'TEST', balance: 1000 }; }
    async subscribeTicks(symbol, cb) { this.cb = cb; return; }
    async openContract() { return { contract_id: 1 }; }
    async history() { return []; }
    close() { this.closed = true; }
  }
  global.DerivClient = FakeClient;
  global.BC = BC;
  await elements.get('btnStart').click();
  assert.strictEqual(elements.get('connText').textContent, 'EA live');
  // find the client instance via logging? recreate reference impossible; hook FakeClient.last
  assert.ok(FakeClient.last, 'client created');
  const client = FakeClient.last;
  let price = 8000;
  for (let i = 1; i <= 12; i++) {
    price -= 0.02;
    client.cb({ epoch: 1700000000 + i, quote: price });
  }
  price += 8;
  client.cb({ epoch: 1700000000 + 13, quote: price });
  const mem = JSON.parse(localStorage.getItem('bc_memory'));
  assert.deepStrictEqual(mem.BOOM1000, [13], 'live spike interval must be learned');
  assert.strictEqual(elements.get('spikesSeen').textContent, '1');
  assert.strictEqual(elements.get('sinceNum').textContent, '0');
  assert.ok(elements.get('lastPrice').textContent === String(price));
  await elements.get('btnStop').click();
  assert.strictEqual(elements.get('connText').textContent, 'offline');
  assert.strictEqual(client.closed, true);

  // Clear learned data works
  await navButtons[3].click();
  await elements.get('btnForget').click();
  const mem2 = JSON.parse(localStorage.getItem('bc_memory'));
  assert.deepStrictEqual(mem2.BOOM1000, []);

  console.log('app.js: DOM smoke assertions passed');
})().catch((err) => { console.error(err); process.exit(1); });

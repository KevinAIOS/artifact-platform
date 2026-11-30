// node --test tests/test_classes_empty_dispatch.js
// 「全部类」空态发送（2026-11-23 规则）：不 @ 时不传 harnessId，服务端选本机第一个能派发的助手；
// 文案不说「总是 Grok Bot」也不说「总是 Claude」，扫描给出 defaultHarness 时写它的名字；
// @ 菜单来自扫描里 dispatchable 的助手；已知但不能派发的 @ 照样传给服务端（由服务端报错，不静默回退）；
// ?empty=1 预览绝不派发。用极简 DOM 桩，不连任何真实接口。
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const SRC = fs.readFileSync(path.join(__dirname, '..', 'classes-empty.js'), 'utf8');

const SCAN = {
  ok: true,
  defaultHarness: 'codex', defaultHarnessName: 'Codex',
  harnesses: [
    { id: 'claude', name: 'Claude', dispatchable: false },
    { id: 'codex', name: 'Codex', dispatchable: true },
    { id: 'cursor', name: 'Cursor', apiOnly: true, dispatchable: false },
    { id: 'opencode', name: 'OpenCode', dispatchable: true },
    { id: 'grok-bot-box', name: 'Grok Bot', apiOnly: true, dispatchable: false },
  ],
};

const INSTALL_TIP = '这台跑面板接口的机器上还没有可派发的助手。请先在这台机器上安装 harness，再发送。没有改发给别的助手。';

const SCAN_NONE = {
  ok: true,
  defaultHarness: null, defaultHarnessName: null, defaultReason: INSTALL_TIP,
  harnesses: [
    { id: 'claude', name: 'Claude', dispatchable: false },
    { id: 'codex', name: 'Codex', dispatchable: false },
    { id: 'cursor', name: 'Cursor', apiOnly: true, dispatchable: false },
    { id: 'opencode', name: 'OpenCode', dispatchable: false },
    { id: 'grok-bot-box', name: 'Grok Bot', apiOnly: true, dispatchable: false },
  ],
};

function makeEnv({ search = '', api = 'http://api.test', scan = SCAN, dispatchRes } = {}) {
  const els = {};
  function el(id) {
    const e = {
      id, value: '', textContent: '', innerHTML: '', hidden: false, disabled: false,
      dataset: {}, style: {}, scrollLeft: 0, selectionStart: null, offsetHeight: 40,
      classList: { add() {}, remove() {}, toggle() {} },
      listeners: {},
      setAttribute() {}, removeAttribute() {},
      addEventListener(t, fn) { (this.listeners[t] = this.listeners[t] || []).push(fn); },
      closest() { return e; },
      querySelector() { return null; }, querySelectorAll() { return []; },
      getBoundingClientRect() { return { left: 0, top: 0, bottom: 20, width: 300 }; },
      focus() {}, setSelectionRange() {}, appendChild() {},
    };
    return e;
  }
  const document = {
    body: el('body'),
    getElementById(id) { if (id === 'mention-menu' && !els[id]) return null; return els[id] || (els[id] = el(id)); },
    createElement() { const e = el('created'); return e; },
    addEventListener() {},
  };
  document.body.appendChild = (e) => { els[e.id] = e; };
  const fetches = [];
  const window = {
    ARTIFACT_API: api, innerWidth: 1200, innerHeight: 800,
    addEventListener() {},
  };
  const ctx = {
    window, document, location: { search }, URLSearchParams,
    setTimeout() {}, Date,
    fetch(url, opts) {
      fetches.push({ url, opts });
      if (url.endsWith('/harnesses')) {
        if (!scan) return Promise.reject(new Error('down'));
        return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(scan) });
      }
      const r = dispatchRes || { status: 200, body: { ok: true, jobId: 'hj-1', harness: { id: 'codex', name: 'Codex' }, status: 'running' } };
      return Promise.resolve({ ok: r.status < 400, status: r.status, json: () => Promise.resolve(r.body) });
    },
  };
  ctx.window.window = ctx.window;
  vm.createContext(ctx);
  vm.runInContext(SRC, ctx);
  return { ctx, els, fetches, CE: ctx.window.CLASSES_EMPTY };
}

async function renderReady(env, opts) {
  env.CE.render(opts);
  await new Promise((r) => setImmediate(r)); // let GET /harnesses resolve
}

function openMenu(env, text) {
  const input = env.els['utter-input'];
  input.value = text; input.selectionStart = text.length;
  for (const fn of input.listeners.input) fn({});
  return env.els['mention-menu'] ? env.els['mention-menu'].innerHTML : '';
}

async function send(env, text) {
  const input = env.els['utter-input'];
  input.value = text;
  const form = env.els['utter-form'];
  for (const fn of form.listeners.submit) fn({ preventDefault() {} });
  await new Promise((r) => setImmediate(r));
  return env.fetches.filter((f) => f.url.endsWith('/harnesses/dispatch'));
}

test('不 @：不传 harnessId（服务端选第一个能派发的）；文案写扫描给的默认名，不写死 Grok Bot／Claude', async () => {
  const env = makeEnv();
  await renderReady(env, { preview: false });
  const fetchesBefore = env.fetches.length;
  const d = await send(env, '帮我把本周进展放上看板');
  assert.equal(d.length, 1);
  const body = JSON.parse(d[0].opts.body);
  assert.equal(body.utterance, '帮我把本周进展放上看板');
  assert.equal(body.harnessId, undefined);
  assert.ok(env.fetches.length > fetchesBefore);
  const note = env.els['utter-note'].textContent;
  assert.match(note, /Codex/);
  assert.doesNotMatch(note, /Grok Bot/);
  assert.doesNotMatch(note, /Claude/);
});

test('扫描没回来：不 @ 的等待文案说「本机第一个能派发的助手」', async () => {
  const env = makeEnv({ scan: null, dispatchRes: { status: 200, body: { ok: true, status: 'running' } } });
  await renderReady(env, { preview: false });
  const input = env.els['utter-input'];
  input.value = '做个板';
  for (const fn of env.els['utter-form'].listeners.submit) fn({ preventDefault() {} });
  const pending = env.els['utter-note'].textContent; // 同步读：服务端回应之前的等待文案
  assert.match(pending, /本机第一个能派发的助手/);
  assert.doesNotMatch(pending, /Grok Bot|Claude|Codex/);
  const d = env.fetches.filter((f) => f.url.endsWith('/harnesses/dispatch'));
  assert.equal(JSON.parse(d[0].opts.body).harnessId, undefined);
});

test('@ 菜单来自扫描里 dispatchable 的助手，不是写死的 Claude／Codex 两项', async () => {
  const env = makeEnv();
  await renderReady(env, { preview: false });
  const menu = openMenu(env, '@');
  assert.match(menu, /@Codex/);
  assert.match(menu, /@OpenCode/); // 扫描说能派发就出现
  assert.doesNotMatch(menu, /@Claude/); // 扫描说不能派发
  assert.doesNotMatch(menu, /@Grok Bot/);
  assert.doesNotMatch(menu, /@Cursor/);
});

test('@ 覆盖默认；已知但不能派发的 @ 也照样传 harnessId，由服务端报错', async () => {
  for (const [text, id] of [['@Codex 做个板', 'codex'], ['@Claude 做个板', 'claude'], ['@OpenCode 做个板', 'opencode'],
    ['@Grok Bot 做个板', 'grok-bot-box'], ['@grok 做个板', 'grok-bot-box'], ['@Cursor 做个板', 'cursor']]) {
    const env = makeEnv();
    await renderReady(env, { preview: false });
    const d = await send(env, text);
    assert.equal(JSON.parse(d[0].opts.body).harnessId, id, text);
  }
});

test('服务端拒绝（不能派发／一个都没有）：显示服务端的中文报错，不改发', async () => {
  const msg = INSTALL_TIP;
  const env = makeEnv({ dispatchRes: { status: 400, body: { ok: false, error: msg } } });
  await renderReady(env, { preview: false });
  const d = await send(env, '做个板');
  await new Promise((r) => setImmediate(r));
  assert.equal(d.length, 1);
  assert.equal(env.els['utter-note'].textContent, msg);
});

test('@Claudex 不会被当成 @Claude（整名边界）', async () => {
  const env = makeEnv();
  await renderReady(env, { preview: false });
  const d = await send(env, '@Claudex 做个板');
  assert.equal(JSON.parse(d[0].opts.body).harnessId, undefined);
});

test('?empty=1 预览：绝不派发；文案说第一个能派发的助手（带扫描名），不说 Grok Bot', async () => {
  const env = makeEnv({ search: '?empty=1' });
  assert.equal(env.CE.isPreview(), true);
  await renderReady(env, { preview: true });
  const d = await send(env, '帮我把本周进展放上看板');
  assert.equal(d.length, 0);
  const note = env.els['utter-note'].textContent;
  assert.match(note, /预览/);
  assert.match(note, /第一个能派发的助手/);
  assert.match(note, /Codex/);
  assert.doesNotMatch(note, /Grok Bot/);
  assert.doesNotMatch(note, /Claude/);
  const d2 = await send(env, '@Codex 做个板');
  assert.equal(d2.length, 0);
  const d3 = await send(env, '@Grok Bot 做个板');
  assert.equal(d3.length, 0);
  assert.ok(env.fetches.every((f) => !f.opts || !f.opts.method || f.opts.method === 'GET'), 'preview only GETs');
});

test('占位文案：锁定的浅色虚字「@你有的harness，想把哪些进展放到这块看板上」，不写死默认对象', () => {
  const m = SRC.match(/PLACEHOLDER = "([^"]*)"/);
  assert.ok(m);
  assert.equal(m[1], '@你有的harness，想把哪些进展放到这块看板上');
  assert.doesNotMatch(m[1], /Grok Bot|Claude|Codex/);
});

test('扫描一个都不能派发：发送前说明行就是安装提示；照样发送，显示服务端 400 同一句', async () => {
  const env = makeEnv({ scan: SCAN_NONE, dispatchRes: { status: 400, body: { ok: false, error: INSTALL_TIP } } });
  await renderReady(env, { preview: false });
  assert.equal(env.els['utter-note'].textContent, INSTALL_TIP);
  // 打字不会把安装提示清掉
  const input = env.els['utter-input'];
  input.value = '做个板'; input.selectionStart = 3;
  for (const fn of input.listeners.input) fn({});
  assert.equal(env.els['utter-note'].textContent, INSTALL_TIP);
  const d = await send(env, '做个板');
  await new Promise((r) => setImmediate(r));
  assert.equal(d.length, 1);
  assert.equal(JSON.parse(d[0].opts.body).harnessId, undefined);
  assert.equal(env.els['utter-note'].textContent, INSTALL_TIP);
  assert.equal(env.els['utter-note'].dataset.kind, 'err');
});

test('扫描没给 defaultReason 也用本地同一句（一处文案）', async () => {
  const scan = Object.assign({}, SCAN_NONE); delete scan.defaultReason;
  const env = makeEnv({ scan });
  await renderReady(env, { preview: false });
  assert.equal(env.els['utter-note'].textContent, INSTALL_TIP);
  assert.ok(SRC.includes('"' + INSTALL_TIP + '"'));
});

test('有能派发的助手：不显示安装提示', async () => {
  const env = makeEnv();
  await renderReady(env, { preview: false });
  assert.equal(env.els['utter-note'].textContent, '');
  assert.doesNotMatch(SRC.match(/PLACEHOLDER = "([^"]*)"/)[1], /安装/);
});

test('?empty=1 预览 + 一个都不能派发：提示照样从扫描出现，但绝不派发', async () => {
  const env = makeEnv({ search: '?empty=1', scan: SCAN_NONE });
  await renderReady(env, { preview: true });
  assert.equal(env.els['utter-note'].textContent, INSTALL_TIP);
  const d = await send(env, '做个板');
  assert.equal(d.length, 0);
  assert.ok(env.fetches.every((f) => !f.opts || !f.opts.method || f.opts.method === 'GET'), 'preview only GETs');
});

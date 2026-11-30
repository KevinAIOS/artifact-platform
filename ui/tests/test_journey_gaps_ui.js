// node --test tests/test_journey_gaps_ui.js
// 2026-11-24 旅程缺口（UI 侧）：
//   1. 有内容的全部类：标题下有日常输入框，没有示例底图；空店仍是锁定空态；?empty=1 绝不 POST。
//   2. 发送后的交接：空态→有内容（任务进行中）「已交给 … 处理…」不丢；完成／失败说明留在真看板上；
//      发 artifact:store-changed，顶栏（nav.js）会重读 /pages，目录会重读。
//   3. 页不在店里：显示输入框和回全部类的路；派发带上 pageRef；不自动插入任何页。
//   4. 安装／恢复步骤：没有可派发助手 → 锁定句 + 服务端的安装步骤（写明 API 主机）；
//      窗口状态上报缺失／停了且有灯看板 → 恢复命令；not_attached 安静（不出现接入／grokbot launch 文案）；不出被否掉的横幅。
// 极简 DOM 桩 + 可控定时器，不连真实接口、不碰任何店文件、不真派发。
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const UI = fs.existsSync(path.join(__dirname, '..', 'ui', 'classes-empty.js')) ? path.join(__dirname, '..', 'ui') : path.join(__dirname, '..');
const read = (f) => fs.readFileSync(path.join(UI, f), 'utf8');

const INSTALL_TIP = '这台跑面板接口的机器上还没有可派发的助手。请先在这台机器上安装 harness，再发送。没有改发给别的助手。';
const PLACEHOLDER = '@你有的harness，想把哪些进展放到这块看板上';
const DAILY_PLACEHOLDER = '说一句话，交给扫描到的第一个可派发助手（@ 可换）';
const BANNER = [/ab-note/, /bots-status-warn/, /窗口状态流未连接或已过期/, /窗口状态缓存已过期/, /绿灯\/红灯按任务回退/,
  /窗口状态实时/, /正在读取窗口状态/, /data-kind="warn"/, /提示/];

const SCAN_OK = { ok: true, defaultHarness: 'claude', defaultHarnessName: 'Claude',
  harnesses: [{ id: 'claude', name: 'Claude', dispatchable: true }, { id: 'codex', name: 'Codex', dispatchable: false }] };
const STEPS = [
  { id: 'claude', name: 'Claude Code', command: 'npm install -g @anthropic-ai/claude-code && claude' },
  { id: 'codex', name: 'Codex', command: 'npm install -g @openai/codex && codex login' },
  { id: 'opencode', name: 'OpenCode', command: 'npm install -g opencode-ai && opencode auth login' },
];
const SCAN_NONE = { ok: true, defaultHarness: null, defaultHarnessName: null, defaultReason: INSTALL_TIP, installSteps: STEPS,
  harnesses: [{ id: 'claude', name: 'Claude', dispatchable: false }, { id: 'codex', name: 'Codex', dispatchable: false }] };
const TASK = { id: '1', name: '写周报', reference: 'task://a', classes: ['任务'], signals: [], ontology: { class: ['任务'], status: '进行中' } };
const FILLED = { classes: [{ name: '任务', count: 1, status: { '进行中': 1 }, instances: [TASK] }], artifacts: [TASK] };
const AGENT_PAGE = { reference: 'page://agent', name: '岗位看板', brick: 'agent-board' };
const ST = {
  missing: { ok: true, statusKind: 'missing' },
  stale: { ok: true, statusKind: 'stale', statusOriginHost: 'mac-1' },
  not_attached: { ok: true, statusKind: 'not_attached', watcherLive: true, statusOriginHost: 'mac-1' },
  live: { ok: true, statusKind: 'live', statusConnected: true },
};

function classList() {
  const set = new Set();
  return {
    add: (...c) => c.forEach((x) => set.add(x)), remove: (...c) => c.forEach((x) => set.delete(x)),
    toggle: (c, on) => { const v = on === undefined ? !set.has(c) : !!on; if (v) set.add(c); else set.delete(c); return v; },
    contains: (c) => set.has(c),
  };
}
function makeEl(id, doc) {
  const e = {
    id, value: '', textContent: '', innerHTML: '', hidden: false, disabled: false,
    dataset: {}, style: {}, scrollLeft: 0, selectionStart: null, offsetHeight: 40,
    classList: classList(), listeners: {}, attrs: {}, parentNode: null,
    setAttribute(k, v) { this.attrs[k] = String(v); }, removeAttribute(k) { delete this.attrs[k]; },
    addEventListener(t, fn) { (this.listeners[t] = this.listeners[t] || []).push(fn); },
    closest() { return e; }, querySelector() { return null; }, querySelectorAll() { return []; },
    getBoundingClientRect() { return { left: 0, top: 0, bottom: 20, width: 300 }; },
    focus() {}, setSelectionRange() {}, scrollIntoView() {},
    appendChild(child) { child.parentNode = e; if (child.id) doc._els[child.id] = child; return child; },
    removeChild(child) { if (child.id && doc._els[child.id] === child) delete doc._els[child.id]; return child; },
  };
  return e;
}

// 一个带事件总线和可控定时器的窗口。
function makeWindow(api) {
  const handlers = {};
  const fired = [];
  const window = {
    ARTIFACT_API: api, innerWidth: 1200, innerHeight: 800,
    addEventListener(t, fn) { (handlers[t] = handlers[t] || []).push(fn); },
    dispatchEvent(ev) { fired.push(ev.type); (handlers[ev.type] || []).forEach((fn) => fn(ev)); return true; },
  };
  window.window = window;
  return { window, fired };
}
function CustomEvent(type, init) { this.type = type; this.detail = (init && init.detail) || null; }

function makeIndex({ search = '', store = { classes: [], artifacts: [] }, scan = SCAN_OK, pages = [], status = ST.live } = {}) {
  const doc = { _els: {} };
  const known = new Set(['catalog-root', 'catalog-sub', 'catalog-compose']);
  const dyn = () => doc._els['catalog-root'].innerHTML + doc._els['catalog-compose'].innerHTML;
  doc.getElementById = (id) => {
    if (doc._els[id]) return doc._els[id];
    if (known.has(id) || (id !== 'mention-menu' && dyn().includes('id="' + id + '"'))) return (doc._els[id] = makeEl(id, doc));
    return null;
  };
  doc.querySelector = (sel) => (sel[0] === '#' && !sel.includes(' ') ? doc.getElementById(sel.slice(1)) : null);
  doc.querySelectorAll = () => [];
  doc.createElement = () => makeEl('', doc);
  doc.addEventListener = () => {};
  doc.readyState = 'complete';
  doc.body = makeEl('body', doc);
  doc.body.dataset.page = 'index';
  for (const id of known) doc._els[id] = makeEl(id, doc);
  doc._els['catalog-compose'].hidden = true;

  const state = { store, scan, pages, status, job: { status: 'running' } };
  const fetches = [];
  const timers = [];
  const { window, fired } = makeWindow('http://api.test');
  const ctx = {
    window, document: doc, location: { search, hash: '', pathname: '/index.html' }, URLSearchParams, CustomEvent,
    history: { replaceState() {} }, Date, console,
    setTimeout(fn) { timers.push(fn); return timers.length; },
    fetch(url, opts) {
      const method = (opts && opts.method) || 'GET';
      const p = url.replace('http://api.test', '');
      fetches.push({ p, method, body: opts && opts.body });
      let body;
      if (p === '/classes') body = { ok: true, items: state.store.classes };
      else if (p === '/artifacts') body = { ok: true, artifacts: state.store.artifacts };
      else if (p === '/harnesses') body = state.scan;
      else if (p === '/pages') body = { ok: true, pages: state.pages };
      else if (p === '/grok-status') body = state.status;
      else if (p === '/harnesses/dispatch') body = { ok: true, jobId: 'hj-1', harness: { id: 'claude', name: 'Claude' }, status: 'running' };
      else if (p.startsWith('/harnesses/jobs/')) body = Object.assign({ ok: true, jobId: 'hj-1' }, state.job);
      else body = { ok: false, error: 'unexpected ' + p };
      return Promise.resolve({ ok: body.ok !== false, status: body.ok === false ? 404 : 200, json: () => Promise.resolve(body) });
    },
  };
  Object.assign(window, { document: doc, fetch: ctx.fetch, setTimeout: ctx.setTimeout, CustomEvent });
  vm.createContext(ctx);
  for (const f of ['nav.js', 'compose-help.js', 'classes-empty.js', 'classes-live.js']) vm.runInContext(read(f), ctx, { filename: f });
  const runTimers = () => { const q = timers.splice(0); q.forEach((fn) => fn()); };
  return { ctx, doc, state, fetches, fired, timers, runTimers, root: doc._els['catalog-root'], compose: doc._els['catalog-compose'],
    el: (id) => doc._els[id] };
}

const tick = async () => { for (let i = 0; i < 8; i++) await new Promise((r) => setImmediate(r)); };
async function send(env, text) {
  env.el('utter-input').value = text;
  for (const fn of env.el('utter-form').listeners.submit) fn({ preventDefault() {} });
  await tick();
}
const posts = (env) => env.fetches.filter((f) => f.method === 'POST');
const count = (env, p) => env.fetches.filter((f) => f.p === p).length;

test('有内容：标题下日常输入框、没有示例底图；空店：锁定空态；?empty=1 不 POST', async () => {
  const filled = makeIndex({ store: FILLED });
  await tick();
  assert.equal(filled.doc.body.classList.contains('catalog-empty'), false);
  assert.equal(filled.compose.hidden, false);
  assert.equal(filled.compose.dataset.mode, 'daily');
  assert.ok(filled.compose.innerHTML.includes('placeholder="' + DAILY_PLACEHOLDER + '"'));
  assert.ok(!filled.compose.innerHTML.includes(PLACEHOLDER));
  assert.doesNotMatch(filled.root.innerHTML, /ce-sample|ce-stage/);
  assert.match(filled.root.innerHTML, /任务状态/);

  const empty = makeIndex();
  await tick();
  assert.equal(empty.doc.body.classList.contains('catalog-empty'), true);
  assert.equal(empty.compose.dataset.mode, 'empty');
  assert.match(empty.root.innerHTML, /ce-sample/);
  assert.ok(empty.compose.innerHTML.includes('placeholder="' + PLACEHOLDER + '"'));

  const preview = makeIndex({ search: '?empty=1', store: FILLED });
  await tick();
  assert.equal(preview.compose.dataset.mode, 'preview');
  await send(preview, '做个板');
  await send(preview, '@Claude 做个板');
  assert.equal(posts(preview).length, 0, '?empty=1 never POSTs');
  assert.match(preview.el('utter-note').textContent, /预览/);
});

test('空店发送：任务中途店里有了内容 → 等待说明不丢；完成说明留在真看板；发 store-changed，顶栏重读', async () => {
  const env = makeIndex();
  await tick();
  const form = env.el('utter-form');
  await send(env, '把本周进展放到周报看板上');
  assert.equal(posts(env).length, 1);
  assert.equal(JSON.parse(posts(env)[0].body).pageRef, undefined);
  const note = env.el('utter-note');
  assert.match(note.textContent, /^已交给 Claude 处理…$/);
  const navBefore = count(env, '/pages');

  // 助手边跑边写：店里有了内容；运行中第 5 次轮询会发 progress 事件，目录重读成真看板
  env.state.store = FILLED;
  for (let i = 0; i < 5; i++) { env.runTimers(); await tick(); }
  assert.ok(env.fired.includes('artifact:store-changed'), 'progress event');
  assert.equal(env.doc.body.classList.contains('catalog-empty'), false, '空态→有内容');
  assert.match(env.root.innerHTML, /任务状态/);
  assert.equal(env.compose.dataset.mode, 'daily');
  assert.equal(env.el('utter-form'), form, '同一个输入框');
  assert.equal(env.el('utter-note'), note);
  assert.match(note.textContent, /已交给 Claude 处理…/, '等待说明不丢');
  assert.equal(note.dataset.kind, 'pending');
  // 打字不会清掉等待说明
  env.el('utter-input').value = '再加'; for (const fn of env.el('utter-input').listeners.input) fn({});
  assert.equal(note.dataset.kind, 'pending');

  env.state.job = { status: 'done', message: '已建「周报看板」（page://weekly），写了 3 条进展。' };
  env.state.pages = [{ reference: 'page://weekly', name: '周报看板', brick: 'canvas' }];
  const firedBefore = env.fired.length;
  env.runTimers(); await tick();
  assert.equal(note.textContent, '已建「周报看板」（page://weekly），写了 3 条进展。');
  assert.equal(note.dataset.kind, 'ok');
  assert.ok(env.fired.slice(firedBefore).includes('artifact:store-changed'), 'done event');
  assert.ok(count(env, '/pages') > navBefore, 'nav.js 重读了 /pages（顶栏会出现新页）');
  assert.match(env.root.innerHTML, /任务状态/);
  assert.equal(env.timers.length, 0, '不再轮询');
});

test('失败说明同样留在真看板上，并发 store-changed', async () => {
  const env = makeIndex();
  await tick();
  await send(env, '做个板');
  env.state.store = FILLED;
  env.state.job = { status: 'error', error: 'Claude 退出码 1：没有登录' };
  env.runTimers(); await tick();
  assert.equal(env.el('utter-note').textContent, 'Claude 退出码 1：没有登录');
  assert.equal(env.el('utter-note').dataset.kind, 'err');
  assert.ok(env.fired.includes('artifact:store-changed'));
  assert.equal(env.doc.body.classList.contains('catalog-empty'), false);
  assert.equal(env.compose.dataset.mode, 'daily');
});

test('有内容的全部类也能发：同一条派发路径（不 @ 不传 harnessId），完成后发事件', async () => {
  const env = makeIndex({ store: FILLED });
  await tick();
  await send(env, '做一页本周任务看板');
  const p = posts(env);
  assert.equal(p.length, 1);
  assert.equal(p[0].p, '/harnesses/dispatch');
  assert.deepEqual(JSON.parse(p[0].body), { utterance: '做一页本周任务看板' });
  env.state.job = { status: 'done', message: '' };
  env.runTimers(); await tick();
  assert.equal(env.el('utter-note').textContent, '已交给 Claude 处理完成。');
  assert.ok(env.fired.includes('artifact:store-changed'));
});

test('没有可派发助手：锁定句 + 可复制的安装步骤（写明 API 主机）；空态、日常都一样，不是横幅', async () => {
  for (const store of [{ classes: [], artifacts: [] }, FILLED]) {
    const env = makeIndex({ store, scan: SCAN_NONE });
    await tick();
    assert.equal(env.el('utter-note').textContent, INSTALL_TIP);
    const steps = env.el('utter-steps');
    assert.equal(steps.hidden, false);
    assert.match(steps.innerHTML, /在 api\.test 上装其中一个/);
    for (const s of STEPS) assert.ok(steps.innerHTML.includes('<code>' + s.command.replace(/&/g, '&amp;') + '</code>'), s.id);
    for (const re of BANNER) assert.doesNotMatch(steps.innerHTML, re);
  }
  const ok = makeIndex({ store: FILLED });
  await tick();
  assert.equal(ok.el('utter-steps').hidden, true, '有可派发助手：不出安装步骤');
});

test('窗口状态上报：缺失／停了且有灯看板 → 恢复命令；not_attached／live／没有灯看板／空态 → 安静', async () => {
  const cases = [
    [{ store: FILLED, pages: [AGENT_PAGE], status: ST.missing }, /install-status-reporter\.py --publish http:\/\/api\.test/],
    [{ store: FILLED, pages: [AGENT_PAGE], status: ST.stale }, /launchctl kickstart -k gui\/\$\(id -u\)\/com\.aios\.artifact-status-reporter/],
    [{ store: FILLED, pages: [AGENT_PAGE], status: ST.not_attached }, null],
    [{ store: FILLED, pages: [AGENT_PAGE], status: ST.live }, null],
    [{ store: FILLED, pages: [], status: ST.missing }, null],
    [{ pages: [], status: ST.missing }, null],
  ];
  for (const [opts, want] of cases) {
    const env = makeIndex(opts);
    await tick();
    const steps = env.el('utter-steps');
    const label = JSON.stringify(opts.status) + ' pages=' + (opts.pages || []).length;
    if (want) { assert.equal(steps.hidden, false, label); assert.match(steps.innerHTML, want, label); }
    else assert.equal(steps.hidden, true, label);
    assert.doesNotMatch(steps.innerHTML, /窗口还没接到 Grok Bot/);
    assert.doesNotMatch(steps.innerHTML, /grokbot launch/, label);
    for (const re of BANNER) assert.doesNotMatch(steps.innerHTML, re, label);
  }
  const H = makeIndex().ctx.window.COMPOSE_HELP;
  const stale = H.reporterHtml(ST.stale, [AGENT_PAGE], 'http://b:8870');
  assert.match(stale, /systemctl --user restart artifact-status-reporter/);
  assert.match(stale, /--publish http:\/\/b:8870/);
  assert.match(stale, /mac-1/);
});

// ---------- 业务页：页不在店里 ----------
function makePage({ pages = {}, ref = 'page://agent' } = {}) {
  const doc = { _els: {} };
  doc.getElementById = (id) => doc._els[id] || (doc._els[id] = makeEl(id, doc));
  doc.querySelector = () => null; doc.querySelectorAll = () => [];
  doc.addEventListener = () => {}; doc.readyState = 'complete';
  doc.body = makeEl('body', doc); doc.body.dataset.page = 'page';
  doc._els['page-utter'] = makeEl('page-utter', doc); doc._els['page-utter'].hidden = true;
  const state = { pages };
  const fetches = [];
  const { window, fired } = makeWindow('http://api.test');
  const ctx = {
    window, document: doc, location: { search: '?ref=' + encodeURIComponent(ref) }, URLSearchParams, CustomEvent, console,
    fetch(url, opts) {
      const p = url.replace('http://api.test', '');
      fetches.push({ p, method: (opts && opts.method) || 'GET' });
      const m = p.match(/^\/pages\/(.+)$/);
      const page = m && state.pages[decodeURIComponent(m[1])];
      const body = page ? { ok: true, page } : { ok: false, error: 'page not found' };
      return Promise.resolve({ ok: !!page, status: page ? 200 : 404, json: () => Promise.resolve(body) });
    },
  };
  vm.createContext(ctx);
  vm.runInContext(read('page.js'), ctx, { filename: 'page.js' });
  return { ctx, doc, state, fetches, fired, window };
}

test('页不在店里：输入框显示、有回全部类的路、带 pageRef 派发上下文；不自动建页、不 POST', async () => {
  const env = makePage();
  await tick();
  assert.equal(env.doc._els['page-utter'].hidden, false, '输入框不再藏起来');
  assert.equal(env.doc.body.dataset.brick, 'canvas');
  const html = env.doc._els['page-root'].innerHTML;
  assert.match(html, /page:\/\/agent/);
  assert.match(html, /href="index\.html#classes"/);
  assert.doesNotMatch(html, /upsert_page|MCP/);
  assert.deepEqual(JSON.parse(JSON.stringify(env.ctx.window.PAGE.dispatchContext())), { pageRef: 'page://agent', pageMissing: true });
  assert.ok(env.fetches.every((f) => f.method === 'GET'));
  // 助手建好这一页后（canvas），store-changed 让本页重读：不再是缺页
  env.state.pages['page://agent'] = { reference: 'page://agent', name: '周报', brick: 'canvas', parts: [] };
  env.window.dispatchEvent(new CustomEvent('artifact:store-changed'));
  await tick();
  assert.equal(env.ctx.window.PAGE.dispatchContext().pageMissing, false);
  assert.equal(env.doc._els['page-title'].textContent, '周报');
});

test('岗位看板（agent-board）照旧不放输入框', async () => {
  const env = makePage({ pages: { 'page://agent': { reference: 'page://agent', name: '七岗', brick: 'agent-board', parts: [] } } });
  env.ctx.window.AGENT_BOARD = { mount() {} };
  await tick();
  env.window.dispatchEvent(new CustomEvent('artifact:store-changed'));
  await tick();
  assert.equal(env.doc._els['page-utter'].hidden, true);
  assert.equal(env.doc.body.dataset.brick, 'agent-board');
});

test('registry.dispatchHarness：业务页上下文带 pageRef；不带上下文时 body 不变', async () => {
  const bodies = [];
  const store = {};
  const ctx = {
    window: { ARTIFACT_API: 'http://api.test', DATA: { classes: [], signals: [] } },
    sessionStorage: { getItem: (k) => store[k] || null, setItem: (k, v) => { store[k] = v; } },
    fetch(url, opts) {
      if (opts && opts.method === 'POST') bodies.push(JSON.parse(opts.body));
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ ok: true, artifacts: [], harnesses: [], jobId: 'hj-1' }) });
    },
    console,
  };
  ctx.window.window = ctx.window;
  vm.createContext(ctx);
  vm.runInContext('var window = this.window;' + read('registry.js'), ctx, { filename: 'registry.js' });
  await ctx.window.REGISTRY.dispatchHarness('建这一页', undefined, { pageRef: 'page://agent', pageMissing: true });
  await ctx.window.REGISTRY.dispatchHarness('做个板', 'codex');
  assert.deepEqual(bodies[0], { utterance: '建这一页', pageRef: 'page://agent' });
  assert.deepEqual(bodies[1], { utterance: '做个板', harnessId: 'codex' });
});

test('静态：app.js 业务页输入框带上下文、渲染安装步骤；page.html 有步骤位和 compose-help.js；没有横幅元素', () => {
  const app = read('app.js');
  assert.match(app, /dispatchHarness\(raw, harnessId, pageCtx\)/);
  assert.match(app, /COMPOSE_HELP\.installStepsHtml/);
  const page = read('page.html');
  assert.match(page, /id="utter-steps"/);
  assert.match(page, /compose-help\.js\?v=202611250602/);
  for (const f of ['index.html', 'page.html', 'compose-help.js', 'classes-empty.js', 'classes-live.js', 'style.css', 'classes-live.css']) {
    assert.doesNotMatch(read(f), /ab-note|bots-status-warn/, f);
  }
  assert.doesNotMatch(read('compose-help.js'), /窗口还没接到 Grok Bot|grokbot launch/);
  assert.doesNotMatch(read('agent/board.js'), /ab-attach-steps|窗口还没接到 Grok Bot|grokbot launch/);
});

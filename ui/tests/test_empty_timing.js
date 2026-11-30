// node --test tests/test_empty_timing.js
// 空态时机（t435，2026-11-23）：页面上已经有对应内容，就不是空态；空态不常驻。
//   - 全部类只在 /classes 和 /artifacts 都成功、0 个真实类（synthetic「未分类」不算）且 0 个对象时进空态；
//   - ?empty=1 是强制预览（不派发），不是有数据时的默认；
//   - 有内容 → 真实看板 + 标题下的日常输入框（2026-11-24 t451u／t452u）：没有 body.catalog-empty、没有示例底图、
//     没有空态占位虚字；日常输入框在 #catalog-compose（标题下、#catalog-root 上），占位不写死默认助手；
//   - 读失败 → 原来的读失败提示，不进空态；加载中 → 骨架屏。
//   - index.html 静态标记里没有输入框本身（由 classes-empty.js 挂到 #catalog-compose），也没有旧句「一句话交给本机 harness …」。
// 对本仓库的 UI 目录（tests/ 的上一级）跑一遍。
// 极简 DOM 桩，不连任何真实接口、不碰任何店文件。
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const UI_DIRS = [...new Set([
  path.join(__dirname, '..'),
].map((d) => path.resolve(d)))].filter((d) => fs.existsSync(path.join(d, 'classes-live.js')) && fs.existsSync(path.join(d, 'index.html')));

const PLACEHOLDER = '@你有的harness，想把哪些进展放到这块看板上';
const DAILY_PLACEHOLDER = '说一句话，交给扫描到的第一个可派发助手（@ 可换）';
// 有内容时 #catalog-root 里不该有的空态痕迹（输入框不在 root 里，在 #catalog-compose）
const EMPTY_MARKERS = ['ce-sample', 'ce-dialog', 'ce-stage', 'utter-form', 'utter-input', PLACEHOLDER];
const STAMP = '202611250602';

function classList() {
  const set = new Set();
  return {
    add: (...c) => c.forEach((x) => set.add(x)),
    remove: (...c) => c.forEach((x) => set.delete(x)),
    toggle: (c, on) => { const v = on === undefined ? !set.has(c) : !!on; if (v) set.add(c); else set.delete(c); return v; },
    contains: (c) => set.has(c),
  };
}

function makeEl(id, doc) {
  const e = {
    id, value: '', textContent: '', innerHTML: '', hidden: false, disabled: false,
    dataset: {}, style: {}, scrollLeft: 0, selectionStart: null, offsetHeight: 40,
    classList: classList(), listeners: {}, attrs: {}, parentNode: null, className: '',
    setAttribute(k, v) { this.attrs[k] = String(v); }, removeAttribute(k) { delete this.attrs[k]; },
    addEventListener(t, fn) { (this.listeners[t] = this.listeners[t] || []).push(fn); },
    closest() { return e; },
    querySelector() { return null; }, querySelectorAll() { return []; },
    getBoundingClientRect() { return { left: 0, top: 0, bottom: 20, width: 300 }; },
    focus() {}, setSelectionRange() {}, scrollIntoView() {},
    appendChild(child) { child.parentNode = e; if (child.id) doc._els[child.id] = child; return child; },
    removeChild(child) { if (child.id && doc._els[child.id] === child) delete doc._els[child.id]; child.parentNode = null; return child; },
  };
  return e;
}

function makeEnv(uiDir, { search = '', classes, artifacts, failPath = null } = {}) {
  const doc = { _els: {} };
  const known = new Set(['catalog-root', 'catalog-sub', 'catalog-compose']); // 页面里真有的节点
  // 由 innerHTML 生出来的节点：只有当前 root／输入框宿主的 HTML 里有这个 id 才算存在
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
  doc._els['catalog-root'] = makeEl('catalog-root', doc);
  doc._els['catalog-root'].innerHTML = '<div class="catalog-skeleton skeleton"></div>';
  doc._els['catalog-root'].attrs['aria-busy'] = 'true';
  doc._els['catalog-sub'] = makeEl('catalog-sub', doc);
  doc._els['catalog-compose'] = makeEl('catalog-compose', doc);
  doc._els['catalog-compose'].hidden = true;

  const fetches = [];
  const state = { classes, artifacts, failPath };
  const window = { ARTIFACT_API: 'http://api.test', innerWidth: 1200, innerHeight: 800, addEventListener() {} };
  const ctx = {
    window, document: doc, location: { search, hash: '', pathname: '/index.html' }, URLSearchParams,
    history: { replaceState() {} }, setTimeout() {}, Date, console,
    fetch(url, opts) {
      fetches.push({ url, opts });
      const p = url.replace('http://api.test', '');
      if (state.failPath && p === state.failPath) return Promise.resolve({ ok: false, status: 500, json: () => Promise.resolve({ ok: false, error: 'boom' }) });
      let body;
      if (p === '/classes') body = { ok: true, items: state.classes };
      else if (p === '/artifacts') body = { ok: true, artifacts: state.artifacts };
      else if (p === '/harnesses') body = { ok: true, defaultHarness: 'claude', defaultHarnessName: 'Claude', harnesses: [{ id: 'claude', name: 'Claude', dispatchable: true }] };
      else body = { ok: true, jobId: 'hj-1', status: 'running' };
      return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(body) });
    },
  };
  ctx.window.window = ctx.window;
  ctx.window.CLASSES_EMPTY = undefined;
  vm.createContext(ctx);
  // 与 index.html 相同的加载顺序：classes-empty.js 在前，classes-live.js 在后（后者 load 时自动跑一次）
  vm.runInContext(fs.readFileSync(path.join(uiDir, 'classes-empty.js'), 'utf8'), ctx);
  vm.runInContext(fs.readFileSync(path.join(uiDir, 'classes-live.js'), 'utf8'), ctx);
  return { ctx, doc, fetches, state, root: doc._els['catalog-root'], compose: doc._els['catalog-compose'] };
}

const tick = async () => { for (let i = 0; i < 6; i++) await new Promise((r) => setImmediate(r)); };

const TASK = { id: '1', name: '写周报', reference: 'task://a', classes: ['任务'], signals: [], ontology: { class: ['任务'], status: '进行中' } };
const LOOSE = { id: '2', name: '一张便条', reference: 'note://b', classes: [], signals: [], ontology: {} };

function assertFilled(env, label) {
  const html = env.root.innerHTML;
  assert.equal(env.doc.body.classList.contains('catalog-empty'), false, label + ': body.catalog-empty');
  assert.equal(env.doc.body.dataset.catalogMode, undefined, label + ': data-catalogMode');
  for (const m of EMPTY_MARKERS) assert.ok(!html.includes(m), label + ': 不应出现 ' + m);
  assert.equal(env.doc._els['catalog-sub'].textContent, '', label + ': catalog-sub 句');
  // 日常输入框：在标题下的 #catalog-compose，显示着，是日常模式，不是空态占位
  assert.equal(env.compose.hidden, false, label + ': 日常输入框应显示');
  assert.equal(env.compose.dataset.mode, 'daily', label + ': 日常模式');
  assert.equal(env.ctx.window.CLASSES_EMPTY.mode(), 'daily', label);
  const input = env.doc._els['utter-input'];
  const ph = (input && input.attrs.placeholder) || (env.compose.innerHTML.match(/placeholder="([^"]*)"/) || [])[1];
  assert.equal(ph, DAILY_PLACEHOLDER, label + ': 日常占位');
  assert.doesNotMatch(ph, /Claude|Codex|Grok/, label);
  assert.ok(!env.fetches.some((f) => f.opts && f.opts.method === 'POST'), label + ': 不派发');
}

for (const UI of UI_DIRS) {
  const tag = path.basename(path.dirname(UI)) + '/' + path.basename(UI);

  test(`[${tag}] 有一个真实类（0 个对象）：不是空态，只有真实看板`, async () => {
    const env = makeEnv(UI, { classes: [{ name: '任务', count: 0, instances: [] }], artifacts: [] });
    await tick();
    assertFilled(env, '1 类');
    assert.match(env.root.innerHTML, /data-board="cards"/);
  });

  test(`[${tag}] 有一个对象（没挂类，只出 synthetic 未分类）：不是空态`, async () => {
    const env = makeEnv(UI, { classes: [], artifacts: [LOOSE] });
    await tick();
    assertFilled(env, '1 对象');
    assert.match(env.root.innerHTML, /未分类/);
  });

  test(`[${tag}] 有类有任务：不是空态（无 ?empty=1 绝不进空态）`, async () => {
    const env = makeEnv(UI, { classes: [{ name: '任务', count: 1, status: { '进行中': 1 }, instances: [TASK] }], artifacts: [TASK] });
    await tick();
    assertFilled(env, '有数据');
    assert.match(env.root.innerHTML, /任务状态/);
  });

  test(`[${tag}] 0 真实类 + 0 对象：空态（示例底图 + 浅色占位），不是常驻`, async () => {
    const env = makeEnv(UI, { classes: [], artifacts: [] });
    await tick();
    assert.equal(env.doc.body.classList.contains('catalog-empty'), true);
    assert.equal(env.doc.body.dataset.catalogMode, 'empty');
    assert.match(env.root.innerHTML, /ce-sample/);
    assert.ok(env.compose.innerHTML.includes('placeholder="' + PLACEHOLDER + '"'));
    assert.match(env.compose.innerHTML, /ce-dialog/);
    assert.equal(env.compose.dataset.mode, 'empty');
    assert.doesNotMatch(env.root.innerHTML + env.compose.innerHTML, /<h2|ce-title|ce-kicker|ce-lede|ce-meta|提示/, '没有说教标题／提示条');
  });

  test(`[${tag}] 空态 → 店里有了内容再 load：撤掉 catalog-empty 与示例底图，同一个输入框变成日常输入框`, async () => {
    const env = makeEnv(UI, { classes: [], artifacts: [] });
    await tick();
    assert.equal(env.doc.body.classList.contains('catalog-empty'), true);
    assert.ok(env.doc._els['mention-menu'], '空态挂了 @ 浮层');
    const form = env.doc._els['utter-form'];
    env.state.classes = [{ name: '任务', count: 1, status: { '进行中': 1 }, instances: [TASK] }];
    env.state.artifacts = [TASK];
    env.ctx.window.CLASSES_LIVE.load();
    await tick();
    assertFilled(env, '派发后有内容');
    assert.equal(env.doc._els['utter-form'], form, '同一个输入框节点，没有重挂');
  });

  test(`[${tag}] ?empty=1：有数据也只是强制预览（data-catalogMode=empty-preview），不派发`, async () => {
    const env = makeEnv(UI, { search: '?empty=1', classes: [{ name: '任务', count: 1, instances: [TASK] }], artifacts: [TASK] });
    await tick();
    assert.equal(env.doc.body.dataset.catalogMode, 'empty-preview');
    const form = env.doc._els['utter-form'];
    env.doc._els['utter-input'].value = '做个板';
    for (const fn of form.listeners.submit) fn({ preventDefault() {} });
    await tick();
    assert.ok(!env.fetches.some((f) => f.opts && f.opts.method === 'POST'), 'preview never POSTs');
  });

  test(`[${tag}] 读失败：原来的读失败提示，不进空态`, async () => {
    for (const failPath of ['/classes', '/artifacts']) {
      const env = makeEnv(UI, { classes: [], artifacts: [], failPath });
      await tick();
      assert.equal(env.doc.body.classList.contains('catalog-empty'), false, failPath);
      assert.match(env.root.innerHTML, /没读到店里的数据/, failPath);
      assert.ok(!env.root.innerHTML.includes('ce-dialog'), failPath);
    }
  });

  test(`[${tag}] isEmptyStore：任一真实类或任一对象即非空`, () => {
    const env = makeEnv(UI, { classes: [], artifacts: [] });
    const L = env.ctx.window.CLASSES_LIVE;
    const m = (c, a) => L.model({ items: c }, { artifacts: a });
    assert.equal(L.isEmptyStore(m([], [])), true);
    assert.equal(L.isEmptyStore(m([{ name: 'X', count: 0 }], [])), false);
    assert.equal(L.isEmptyStore(m([], [LOOSE])), false);
    assert.equal(L.wantsEmpty(m([{ name: 'X', count: 0 }], [])), false);
  });

  test(`[${tag}] 首页标记：骨架屏起步，没有常驻输入框／旧占位句；空态样式全部限定在 body.catalog-empty`, () => {
    const html = fs.readFileSync(path.join(UI, 'index.html'), 'utf8');
    assert.match(html, /<h1>全部类<\/h1>/);
    assert.match(html, /catalog-skeleton/);
    assert.doesNotMatch(html, /id="utter-form"|id="utter-input"|utter-talk/);
    assert.doesNotMatch(html, /一句话交给本机 harness/);
    assert.doesNotMatch(html, /catalog-empty/);
    assert.doesNotMatch(html, /默认 Claude/);
    // 输入框宿主：在 h1 之后、#catalog-root 之前
    const iH1 = html.indexOf('<h1>全部类</h1>'), iC = html.indexOf('id="catalog-compose"'), iR = html.indexOf('id="catalog-root"');
    assert.ok(iH1 >= 0 && iC > iH1 && iR > iC, '输入框在标题下、内容上');
    for (const f of ['classes-empty.js', 'classes-live.js', 'compose-help.js', 'nav.js', 'classes-live.css', 'classes-empty.css']) {
      assert.ok(html.includes(f + '?v=' + STAMP), f);
    }
    assert.doesNotMatch(html, /\?v=20261123/);
    const css = fs.readFileSync(path.join(UI, 'classes-empty.css'), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
    const selectors = [];
    css.replace(/([^{}]+)\{/g, (_, s) => { selectors.push(s.trim()); return ''; });
    for (const s of selectors) {
      if (s.startsWith('@media')) continue;
      for (const part of s.split(',')) assert.match(part.trim(), /^body\.catalog-empty\b/, 'unscoped: ' + part.trim());
    }
    const js = fs.readFileSync(path.join(UI, 'classes-empty.js'), 'utf8');
    assert.ok(js.includes('var PLACEHOLDER = "' + PLACEHOLDER + '"'));
  });
}

test('至少找到一个 UI 目录', () => { assert.ok(UI_DIRS.length >= 1); });

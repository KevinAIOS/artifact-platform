// node --test tests/test_no_status_banner.js
// 2026-11-23（t433）：窗口状态流断开／过期／未连接时静默按任务回退，不出横幅、不出提示。
// 看板不渲染 #ab-note；bot 页没有 #bots-status-warn，也不往摘要里塞「运行状态实时」；审查台规则不再宣布回退。
// 灯的回退规则本身不变（见 test_lamp.js），这里再钉一次。
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const UI = path.join(__dirname, '..');
const read = (f) => fs.readFileSync(path.join(UI, f), 'utf8');
globalThis.window = globalThis;
require(path.join(UI, 'compose-help.js'));
require(path.join(UI, 'agent', 'lamp.js'));
require(path.join(UI, 'agent', 'board.js'));
const B = globalThis.AGENT_BOARD;
const L = globalThis.ARTIFACT_LAMP;

const BANNER = [/窗口状态流未连接或已过期/, /绿灯\/红灯按任务回退/, /不代表实时窗口/, /窗口状态缓存已过期/,
  /窗口状态实时/, /窗口状态未连接/, /正在读取窗口状态/, /窗口状态流断开或过期时/, /ab-note/, /运行状态实时/, /运行状态列不可信/];

const PAGE = { reference: 'page://t', name: '测试板', state: {}, parts: [] };
const STATUSES = {
  stale: { ok: true, statusConnected: false, statusKind: 'stale', statusOriginHost: 'host-x',
    statusNote: '窗口状态缓存已过期（来自 host-x，最后心跳 2030-01-01T00:00:00Z），不使用其中的 idle/working。状态流断开或过期。' },
  missing: { ok: true, statusConnected: false, statusKind: 'missing', statusNote: '缺失' },
  waiting_remote: { ok: true, statusConnected: false, statusKind: 'waiting_remote', statusNote: '等远端' },
  live: { ok: true, statusConnected: true, statusKind: 'live', statusFresh: true, statusOriginHost: 'host-x', statusNote: '' },
  not_attached: { ok: true, statusConnected: false, statusKind: 'not_attached', watcherLive: true, statusOriginHost: 'host-x', statusNote: '' },
};

function work() {
  return { ok: true, scope: { page: 'page://t' }, class: '任务', now: '10:05', today: '2030-01-02', dateLabel: '2030-01-02',
    axis: { start: '09:00', end: '10:30' }, roles: [{ ref: 'r1', name: '岗位甲', title: '产品', order: 1, botId: 'b1' }],
    items: [{ ref: 't1', title: '写理由', status: 'doing', role: 'r1', startClock: '09:44', open: true, durationMin: 21 }] };
}
const fakeApi = (status) => ({ get(p) {
  const r = p.split('?')[0];
  if (r === '/work-items') return Promise.resolve(work());
  if (r === '/lamps') return Promise.resolve({ ok: true, rule: 'ui/agent/lamp.js', status, roles: [{ ref: 'r1', lamp: 'green', runState: '', basis: 'task_fallback' }] });
  if (r === '/reviews') return Promise.resolve({ ok: true, records: [], latestByRole: {} });
  return Promise.reject(new Error('unexpected ' + r));
} });

async function renderBoard(status, hash, loaded = true) {
  B._setRoot(null); B._setModel(B.emptyModel(PAGE));
  if (loaded) { B._setApi(fakeApi(status)); await B.refreshAll(); }
  const root = { innerHTML: '', querySelector: () => null, querySelectorAll: () => [] };
  globalThis.location = { hash: hash || '' };
  globalThis.scrollY = 0; globalThis.scrollTo = () => {};
  B._setRoot(root); B.render(false); B._setRoot(null);
  return root.innerHTML;
}

test('看板 chrome：任何状态都不渲染 #ab-note／横幅句子；灯数和时间照常', async () => {
  for (const [k, st] of Object.entries(STATUSES)) {
    for (const hash of ['', '#/review']) {
      const html = await renderBoard(st, hash);
      for (const re of BANNER) assert.doesNotMatch(html, re, `${k} ${hash} ${re}`);
      assert.doesNotMatch(html, /data-kind="(warn|ok|info)"/, k);
      assert.match(html, /class="head"/);
      assert.match(html, /class="counts"/);
      assert.match(html, /10:05/);
    }
  }
  const loading = await renderBoard(null, '', false);
  for (const re of BANNER) assert.doesNotMatch(loading, re, 'loading ' + re);
});

test('任何窗口状态（含 not_attached）看板都不出现接入／grokbot launch 文案或 #ab-attach-steps', async () => {
  for (const k of Object.keys(STATUSES)) {
    const html = await renderBoard(STATUSES[k], '');
    for (const re of BANNER) assert.doesNotMatch(html, re, k);
    assert.doesNotMatch(html, /id="ab-attach-steps"|id="ab-note"|窗口还没接到 Grok Bot|grokbot launch/, k);
  }
});

test('看板 head 里不留空占位：head 的第一个子元素就是 head-meta', async () => {
  const html = await renderBoard(STATUSES.stale, '');
  assert.match(html, /<div class="head">\s*<div class="head-meta">/);
});

test('审查台规则：保留 LEGEND 和黄灯规则，不再宣布回退', async () => {
  const html = await renderBoard(STATUSES.stale, '#/review');
  assert.ok(html.includes(L.LEGEND));
  assert.match(html, /黄灯必须写清等谁和继续条件/);
  assert.doesNotMatch(html, /窗口状态流断开或过期时/);
  assert.doesNotMatch(html, /绿\/红按任务回退/);
});

test('静态：board.js／bots.js／bots.html／样式里没有横幅残留', () => {
  const board = read('agent/board.js');
  assert.doesNotMatch(board, /statusNoteHtml|statusNotice|ab-note/);
  const bots = read('bots.js');
  assert.doesNotMatch(bots, /statusNotice|bots-status-warn|运行状态实时|运行状态列不可信/);
  assert.doesNotMatch(read('bots.html'), /bots-status-warn/);
  assert.doesNotMatch(read('live-bind.css'), /bots-status-warn/);
  assert.doesNotMatch(read('agent/styles.css'), /ab-note/);
  for (const f of fs.readdirSync(UI).filter((f) => /\.(html|js)$/.test(f))) {
    const s = read(f);
    for (const re of [/窗口状态流未连接或已过期/, /窗口状态缓存已过期/, /绿灯\/红灯按任务回退/, /窗口状态实时/, /正在读取窗口状态/]) {
      assert.doesNotMatch(s, re, `${f} ${re}`);
    }
  }
});

// bot 页：最小假 DOM 跑 bots.js。
function runBotsPage(payload) {
  const el = (id) => ({ id, hidden: false, className: '', textContent: '', innerHTML: '',
    querySelector: () => ({ innerHTML: '' }) });
  const nodes = { 'bots-summary': el('bots-summary'), 'bots-table': el('bots-table') };
  const asked = [];
  let ready = null;
  const ctx = {
    window: null, ARTIFACT_LAMP: L, ARTIFACT_API: 'http://x',
    document: {
      getElementById: (id) => { asked.push(id); return nodes[id] || null; },
      querySelectorAll: () => [], addEventListener: (ev, fn) => { if (ev === 'DOMContentLoaded') ready = fn; },
    },
    fetch: () => Promise.resolve({ json: () => Promise.resolve(payload) }),
    setInterval: () => 0, EventSource: function () { return {}; },
  };
  ctx.window = ctx;
  vm.runInNewContext(read('bots.js'), ctx);
  ready();
  return new Promise((r) => setTimeout(r, 20)).then(() => ({ nodes, asked }));
}

test('bot 页：不碰 #bots-status-warn，摘要里没有「运行状态实时」；运行状态列照常显示', async () => {
  const bots = [{ id: 'b1', kind: 'bot', name: '甲', runState: 'working' }];
  for (const [k, st] of Object.entries(STATUSES)) {
    const { nodes, asked } = await runBotsPage(Object.assign({ ok: true, live: true, source: 'mcp', bots }, st));
    assert.ok(!asked.includes('bots-status-warn'), k);
    const sum = nodes['bots-summary'].textContent;
    assert.match(sum, /共 1 条/);
    for (const re of BANNER) assert.doesNotMatch(sum, re, `${k} ${re}`);
  }
});

test('灯回退不变：状态流不实时 → runState 空；进行中绿、暂停 paused、其他红；不编事由', () => {
  for (const k of ['stale', 'missing', 'waiting_remote']) {
    assert.equal(L.effectiveRunState(STATUSES[k], { runState: 'working' }), '', k);
    assert.equal(L.effectiveRunState(STATUSES[k], { runState: 'idle' }), '', k);
  }
  const role = (status) => ({ runState: L.effectiveRunState(STATUSES.stale, { runState: 'idle' }),
    items: status ? [{ status, end: '' }] : [] });
  assert.equal(L.computeLamp(role('doing')), 'green');
  assert.equal(L.computeLamp(role('paused')), 'paused');
  assert.equal(L.computeLamp(role('done')), 'red');
  assert.equal(L.computeLamp(role('')), 'red');
  assert.equal(L.computeLamp(role('blocked')), 'yellow');
  // 不编事由：没有阻塞任务就没有黄灯条目
  assert.equal(L.openItems(role('doing'), 'blocked').length, 0);
});

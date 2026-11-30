// node --test tests/test_board_projection.js
// 看板的时间线／明细／正在做／最近完成／日期条／审查台／灯走工作投影接口（/work-items、/lamps、/reviews）；
// 接口失败可见报错，不回退到 GET /artifacts 前端扫店。通用夹具，不含真实岗位数据。
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const UI = path.join(__dirname, '..');
globalThis.window = globalThis;
require(path.join(UI, 'agent', 'lamp.js'));
require(path.join(UI, 'agent', 'board.js'));
const B = globalThis.AGENT_BOARD;
const L = globalThis.ARTIFACT_LAMP;

const PAGE = { reference: 'page://t', name: '测试板', state: { manager: '老板', now: '12:14', dateLabel: '2026-11-04 周三 · 旧演示' }, parts: [] };

function workResp() {
  return {
    ok: true, scope: { page: 'page://t' }, class: '任务',
    now: '10:05', today: '2030-01-02', clockPinned: false, clockSource: 'live', dateLabel: '2030-01-02 周三 · 美东',
    axis: { start: '09:00', end: '10:30' }, manager: '老板', storeSig: 'sig-1',
    roles: [{ ref: 'r1', name: '岗位甲', title: '产品', order: 1, idleFrom: null, botId: 'b1' },
      { ref: 'r2', name: '岗位乙', title: '技术', order: 2, idleFrom: null, botId: '' }],
    items: [
      { ref: 't-done', title: '写完初稿', status: 'done', role: 'r1', startClock: '09:00', endClock: '09:27', start: '09:00', end: '09:27', open: false,
        durationMin: 27, kr: { ref: 'kr1', label: 'O1 目标 · KR1 结果', missing: false }, summary: '初稿', result: '初稿完成', blocker: null, pauseReason: '' },
      { ref: 't-blk', title: '对外联系', status: 'blocked', role: 'r1', startClock: '09:27', endClock: null, start: '09:27', end: null, open: true,
        durationMin: 38, kr: { ref: 'kr2', label: 'O2 目标 · KR2 触达', missing: false }, blocker: { who: '老板', condition: '老板 批准联系' }, pauseReason: '' },
      { ref: 't-doing', title: '写理由', status: 'doing', role: 'r1', startClock: '09:44', endClock: null, start: '09:44', end: null, open: true,
        durationMin: 21, kr: { ref: 'kr3', label: 'O2 目标 · KR3 名单', missing: false }, blocker: null, pauseReason: '' },
      { ref: 't-nostart', title: '没开始时间的事', status: 'doing', role: 'r1', startClock: null, endClock: null, start: null, end: null, open: true,
        durationMin: null, kr: null, blocker: null, pauseReason: '' },
      { ref: 't-b-doing', title: '乙在做', status: 'doing', role: 'r2', startClock: '09:10', open: true, durationMin: 55, kr: null },
    ],
  };
}
function lampsResp() {
  return {
    ok: true, rule: 'ui/agent/lamp.js', status: { ok: true, statusConnected: false, statusKind: 'stale', statusNote: '过期' },
    roles: [{ ref: 'r1', lamp: 'yellow', runState: '', basis: 'task_blocked' }, { ref: 'r2', lamp: 'green', runState: '', basis: 'task_fallback' }],
  };
}
function reviewsResp() {
  return {
    ok: true, class: '审查记录', order: 'desc', lastReviewAt: '10:01', lastReviewClock: '10:01',
    records: [
      { ref: 'rv2', role: 'r1', at: '10:01', atClock: '10:01', from: 'green', to: 'yellow', basis: '复核：等批准' },
      { ref: 'rv1', role: 'r1', at: '09:04', atClock: '09:04', from: null, to: 'green', basis: '开始写初稿' },
    ],
    latestByRole: { r1: { ref: 'rv2', role: 'r1', at: '10:01', atClock: '10:01', from: 'green', to: 'yellow', basis: '复核：等批准' } },
  };
}

function fakeApi(handlers) {
  const calls = [];
  return {
    calls,
    get(p) {
      calls.push(p);
      const route = p.split('?')[0];
      const h = handlers[route];
      if (!h) return Promise.reject(new Error(`unexpected GET ${route}`));
      try { return Promise.resolve(h(p)); } catch (e) { return Promise.reject(e); }
    },
  };
}
const ok = { '/work-items': workResp, '/lamps': lampsResp, '/reviews': reviewsResp };

async function loaded(handlers) {
  const api = fakeApi(handlers || ok);
  B._setRoot(null);
  B._setApi(api);
  B._setModel(B.emptyModel(PAGE));
  await B.refreshAll();
  return { api, M: B._model() };
}

test('刷新只请求三条投影接口，不 GET /artifacts；范围带 page', async () => {
  const { api } = await loaded();
  const routes = api.calls.map((p) => p.split('?')[0]).sort();
  assert.deepEqual(routes, ['/lamps', '/reviews', '/work-items']);
  for (const p of api.calls) {
    assert.equal(new URLSearchParams(p.split('?')[1]).get('page'), 'page://t');
    assert.ok(!p.startsWith('/artifacts'));
  }
});

test('board.js / page.js 不再拉全店、不再前端拼模型', () => {
  const board = fs.readFileSync(path.join(UI, 'agent', 'board.js'), 'utf8');
  const page = fs.readFileSync(path.join(UI, 'page.js'), 'utf8');
  assert.ok(!board.includes("'/artifacts'"), 'board.js 不应 GET /artifacts');
  assert.ok(!/function buildModel/.test(board), 'buildModel 已移除');
  assert.ok(!/pick\(C\.item\)|hasClass\(/.test(board), '前端不再按 class 扫店');
  assert.ok(!page.includes('API.get("/artifacts")'), 'page.js 挂看板时不拉全店');
});

test('总览：正在做（多条全部列出）、阻塞事由、最近完成用时来自 /work-items', async () => {
  await loaded();
  const html = B.renderOverview();
  assert.match(html, /写理由/);
  assert.match(html, /没开始时间的事/);
  assert.match(html, /O2 目标 · KR3 名单/, 'KR 标签来自接口');
  assert.match(html, /阻塞：等你批准联系/, 'manager 匹配 → 「等你」');
  assert.match(html, /写完初稿<\/div><div class="row-sub">用时 27 分钟/);
  assert.match(html, /岗位乙/);
});

test('日期条和「现在」用接口给的 now/dateLabel，不用页上旧演示时刻', async () => {
  const { M } = await loaded();
  assert.equal(M.now, '10:05');
  assert.equal(M.dateLabel, '2030-01-02 周三 · 美东');
  assert.notEqual(M.now, '12:14');
});

test('岗位页：时间线、任务明细、正在做、最近完成、黄灯事由、最近复核都来自接口', async () => {
  const { M } = await loaded();
  const role = M.roles.find((r) => r.ref === 'r1');
  assert.equal(role.lamp, 'yellow');
  const html = B.renderRole(role);
  // 时间线（gantt）
  assert.match(html, /今日活动时间线/);
  assert.match(html, /data-item="t-blk"/);
  assert.match(html, /现在 10:05/);
  // 任务明细
  assert.match(html, /任务明细/);
  assert.match(html, /9:00–9:27/);
  assert.match(html, /27 分钟/);
  assert.match(html, /等 老板 · 继续条件：老板 批准联系/);
  // 无 start：起止显示「?–现在」，用时「—」，未挂 KR
  assert.match(html, /\?–现在<\/td>\s*<td class="tnum">—<\/td>/);
  assert.match(html, /未挂 KR/);
  // 正在做：nowDoingText 全部列出
  assert.ok(html.includes(`现在正在做</div><div class="fact-value">${L.nowDoingText([{ title: '写理由' }, { title: '没开始时间的事' }], 'yellow', '<br>')}`));
  assert.match(html, /最近完成<\/div><div class="fact-value">写完初稿/);
  assert.match(html, /最近复核 10:01/);
  // 只含本岗任务
  assert.doesNotMatch(html, /乙在做/);
});

test('审查台：记录和最近复核来自 /reviews，新的在上；灯来自 /lamps', async () => {
  await loaded();
  const html = B.renderReview();
  assert.match(html, /最近复核 10:01/);
  assert.ok(html.indexOf('复核：等批准') < html.indexOf('开始写初稿'));
  assert.match(html, /岗位甲/);
  assert.match(html, /class="glyph g-yellow"/);
});

test('/work-items 失败：可见报错，不回退扫店，不画假数据', async () => {
  const { M, api } = await loaded(Object.assign({}, ok, { '/work-items': () => { throw new Error('HTTP 500'); } }));
  assert.equal(M.work.data, null);
  assert.match(M.work.error, /HTTP 500/);
  assert.ok(!api.calls.some((p) => p.startsWith('/artifacts')), '失败后也不去拉全店');
  const root = { innerHTML: '', querySelector: () => null, querySelectorAll: () => [] };
  globalThis.location = { hash: '' };
  globalThis.scrollY = 0; globalThis.scrollTo = () => {};
  B._setRoot(root);
  B.render(false);
  assert.match(root.innerHTML, /role="alert"/);
  assert.match(root.innerHTML, /工作条目接口没接上（\/work-items）：HTTP 500/);
  assert.doesNotMatch(root.innerHTML, /写理由/);
  B._setRoot(null);
});

test('/lamps 失败：灯显示未知并给可见报错；/reviews 失败：审查台可见报错', async () => {
  const { M } = await loaded(Object.assign({}, ok, {
    '/lamps': () => { throw new Error('HTTP 503 node missing'); },
    '/reviews': () => { throw new Error('HTTP 502'); },
  }));
  assert.ok(M.roles.every((r) => r.lamp === 'none'), '不在前端自己算灯');
  const root = { innerHTML: '', querySelector: () => null, querySelectorAll: () => [] };
  globalThis.location = { hash: '#/review' };
  globalThis.scrollY = 0; globalThis.scrollTo = () => {};
  B._setRoot(root);
  B.render(false);
  assert.match(root.innerHTML, /灯接口没接上（\/lamps）：HTTP 503 node missing/);
  assert.match(root.innerHTML, /审查接口没接上（\/reviews）：HTTP 502/);
  assert.doesNotMatch(root.innerHTML, /连不上状态接口|ab-note/, '状态流断开静默回退：只留 /lamps 报错，不出窗口状态横幅');
  B._setRoot(null);
  globalThis.location = { hash: '' };
});

test('点结构树节点：同一条 /work-items，只换过滤条件 kr=', async () => {
  const { api, M } = await loaded();
  const linked = [];
  const el = (ds) => ({ dataset: ds, classList: { toggle: (c, on) => { if (on) linked.push(ds.item || ds.kr); } } });
  const els = [el({ item: 't-blk' }), el({ item: 't-doing' }), el({ kr: 'kr2' })];
  B._setRoot({ querySelectorAll: (sel) => (sel === '[data-item]' ? els.slice(0, 2) : sel === '[data-kr]' ? [els[2]] : []), querySelector: () => null });
  api.calls.length = 0;
  const handlers = Object.assign({}, ok, { '/work-items': () => ({ ok: true, items: [{ ref: 't-blk' }] }) });
  const api2 = fakeApi(handlers);
  B._setApi(api2);
  await B.selectKr(M.roles[0], 'kr2');
  assert.equal(api2.calls.length, 1);
  const q = new URLSearchParams(api2.calls[0].split('?')[1]);
  assert.equal(api2.calls[0].split('?')[0], '/work-items');
  assert.equal(q.get('kr'), 'kr2');
  assert.equal(q.get('role'), 'r1');
  assert.equal(q.get('page'), 'page://t');
  assert.ok(linked.includes('t-blk'));
  assert.ok(!linked.includes('t-doing'));
  B._setRoot(null);
});

test('店签名变了才让结构树 refresh；签名不变不动结构缓存', async () => {
  let sig = 'sig-1';
  const handlers = Object.assign({}, ok, { '/work-items': () => Object.assign(workResp(), { storeSig: sig }) });
  const api = fakeApi(handlers);
  B._setRoot(null); B._setApi(api); B._setModel(B.emptyModel(PAGE));
  B._structCache.clear();
  B._structCache.set('k', { at: Date.now(), data: {}, error: '', pending: false, force: false });
  await B.refreshAll();
  await B.refreshAll();
  assert.equal(B._structCache.get('k').force, false, '签名没变：不强制重算');
  sig = 'sig-2';
  await B.refreshAll();
  assert.equal(B._structCache.get('k').force, true, '签名变了：下次带 refresh=1');
  B._structCache.clear();
  B._setApi(null);
});

test('阻塞任务没写事由：如实显示「没写」，不拿摘要补、不出现「等 ?：」', async () => {
  const w = workResp();
  w.items = [{ ref: 't-x', title: '卡住了', status: 'blocked', role: 'r1', startClock: '09:00', open: true, durationMin: 65,
    summary: '这是摘要不是事由', kr: null, blocker: { who: '', condition: '' } }];
  const { M } = await loaded(Object.assign({}, ok, { '/work-items': () => w }));
  const over = B.renderOverview();
  const role = B.renderRole(M.roles[0]);
  for (const html of [over, role]) {
    assert.match(html, /没写等谁和继续条件/);
    assert.doesNotMatch(html, /等 \?：/);
  }
  assert.doesNotMatch(over, /这是摘要不是事由/);
});

// ---------- 加载骨架：接口回来前按视图给空白骨架，可见正文不写「加载中…」；失败仍可见报错 ----------
const visibleText = (html) => html.replace(/<span class="sr-only">[^<]*<\/span>/g, '').replace(/<h2[^>]*class="sr-only"[^>]*>[^<]*<\/h2>/g, '');
function renderInto(hash) {
  const root = { innerHTML: '', querySelector: () => null, querySelectorAll: () => [] };
  globalThis.location = { hash: hash || '' };
  globalThis.scrollY = 0; globalThis.scrollTo = () => {};
  B._setRoot(root);
  B.render(false);
  B._setRoot(null);
  return root.innerHTML;
}

test('骨架：总览在没数据、没报错时渲染骨架（aria-busy），可见正文不含「加载中…」', () => {
  B._setModel(B.emptyModel(PAGE));
  const html = renderInto('');
  assert.match(html, /class="overview skeleton"/);
  assert.match(html, /aria-busy="true"/);
  assert.match(html, /<span class="sr-only">加载中<\/span>/, '给读屏留一句');
  assert.doesNotMatch(visibleText(html), /加载中/, '可见区不写加载中');
  assert.equal((html.match(/<tr>\s*<td><span class="sk-bar/g) || []).length, 7, '约 7 行占位');
  assert.match(html, /<th>正在做<\/th><th>最近完成<\/th>/, '表头是真实栏目名');
  assert.match(html, /sk-rail/);
  assert.doesNotMatch(html, /role="alert"/);
  globalThis.location = { hash: '' };
});

test('骨架：#/role/x 深链在加载时给岗位骨架（头卡 + 时间线 + 明细），不给结构树做骨架', () => {
  B._setModel(B.emptyModel(PAGE));
  const html = renderInto('#/role/r1');
  assert.match(html, /role-head skeleton/);
  assert.match(html, /今日活动时间线/);
  assert.match(html, /任务明细/);
  assert.doesNotMatch(html, /OKR 树|结构树|tree-o/);
  assert.doesNotMatch(visibleText(html), /加载中/);
  globalThis.location = { hash: '' };
});

test('骨架：审查台在 /reviews 还没到时给两块卡骨架；/reviews 失败仍可见报错不画骨架', async () => {
  B._setModel(B.emptyModel(PAGE));
  let html = renderInto('#/review');
  assert.match(html, /当前的灯/);
  assert.match(html, /审查记录/);
  assert.equal((html.match(/class="panel skeleton" aria-busy="true"/g) || []).length, 2);
  assert.doesNotMatch(visibleText(html), /加载中/);
  await loaded(Object.assign({}, ok, { '/reviews': () => { throw new Error('HTTP 502'); } }));
  html = renderInto('#/review');
  assert.doesNotMatch(html, /skeleton/);
  assert.match(html, /role="alert"[^>]*>审查接口没接上（\/reviews）：HTTP 502/);
  globalThis.location = { hash: '' };
});

test('骨架：/work-items 失败且无数据时不渲染骨架，仍有 role="alert"', async () => {
  await loaded(Object.assign({}, ok, { '/work-items': () => { throw new Error('HTTP 500'); } }));
  const html = renderInto('');
  assert.doesNotMatch(html, /skeleton|aria-busy/);
  assert.match(html, /role="alert"/);
  assert.match(html, /工作条目接口没接上/);
  globalThis.location = { hash: '' };
});

test('骨架：数据到来后骨架消失，总览表还在', async () => {
  B._setModel(B.emptyModel(PAGE));
  assert.match(renderInto(''), /skeleton/);
  await loaded();
  const html = renderInto('');
  assert.doesNotMatch(html, /skeleton|aria-busy/);
  assert.match(html, /class="board-table"/);
  assert.match(html, /岗位甲/);
  globalThis.location = { hash: '' };
});

test('page.html 初始占位是骨架卡，不再闪「加载中…」正文，不写死岗位文案', () => {
  const html = fs.readFileSync(path.join(UI, 'page.html'), 'utf8');
  const m = html.match(/<div id="page-root">([\s\S]*?)\n  <\/div>/);
  assert.ok(m, '找到 #page-root');
  assert.match(m[1], /aria-busy="true"/);
  assert.match(m[1], /class="panel skeleton"/);
  const body = m[1].replace(/<!--[\s\S]*?-->/g, '');
  assert.doesNotMatch(visibleText(body), /加载中/);
  assert.doesNotMatch(body, /岗位|正在做/);
});

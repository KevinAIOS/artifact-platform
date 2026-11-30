// node --test tests/test_board_live.js
// board.js 用共享的 lamp.js，且状态流不新鲜时不把缓存里的 runState 涂到灯上。
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const UI = path.join(__dirname, '..', 'agent');
globalThis.window = globalThis;
require(path.join(UI, 'lamp.js'));
require(path.join(UI, 'board.js'));
const B = globalThis.AGENT_BOARD;

function lampsResp(statusConnected, roles) {
  return { ok: true, rule: 'ui/agent/lamp.js', status: { ok: true, statusConnected, statusKind: statusConnected ? 'live' : 'stale' }, roles };
}
function workResp(items) {
  return { now: '10:00', axis: { start: '09:00', end: '11:00' }, roles: [{ ref: 'r1', name: '甲' }, { ref: 'r2', name: '乙' }], items };
}

test('board.js 没有自己的灯规则副本，computeLamp 就是共享原语', () => {
  const src = fs.readFileSync(path.join(UI, 'board.js'), 'utf8');
  assert.ok(!src.includes("rs === 'working'"), 'board.js 不应再内联 computeLamp 分支');
  const r = { items: [{ status: 'blocked' }], runState: 'working' };
  assert.equal(B.computeLamp(r), globalThis.ARTIFACT_LAMP.computeLamp(r));
});

test('statusConnected=true：灯取 /lamps 的结果（服务端执行 lamp.js），看板不在前端重算', () => {
  const M = B.emptyModel({ reference: 'page://p' });
  M.work.data = workResp([{ ref: 't1', title: '做 A', status: 'doing', open: true, startClock: '09:00', role: 'r1', durationMin: 60 }]);
  M.lamps.data = lampsResp(true, [{ ref: 'r1', lamp: 'red', runState: 'idle' }, { ref: 'r2', lamp: 'green', runState: 'working' }]);
  B._setModel(M); B.assemble();
  assert.equal(M.roles[0].runState, 'idle');
  assert.equal(M.roles[0].lamp, 'red');
  assert.equal(M.roles[1].lamp, 'green');
});

test('statusConnected=false：/lamps 的 runState 为空、按任务回退；看板原样展示，不涂旧 runState', () => {
  const M = B.emptyModel({ reference: 'page://p' });
  M.work.data = workResp([{ ref: 't1', title: '做 A', status: 'doing', open: true, startClock: '09:00', role: 'r1' }]);
  M.lamps.data = lampsResp(false, [{ ref: 'r1', lamp: 'green', runState: '', lastActivity: '' }, { ref: 'r2', lamp: 'red', runState: '' }]);
  B._setModel(M); B.assemble();
  assert.equal(M.roles[0].runState, '');
  assert.equal(M.roles[0].lamp, 'green', '有进行中 → 回退绿');
  assert.equal(M.roles[1].runState, '');
  assert.equal(M.roles[1].lamp, 'red', '没有进行中 → 回退红，旧 working 不算');
  assert.equal(M.roles[0].lastActivityMs, 0);
});

// ---------- 结构树：数据走 /structure，不在前端拼 O/KR ----------
function okrResp(nodes) {
  return {
    ok: true, shape: 'okr', shapeLabel: 'OKR 树', hint: '点目标看挂在上面的事', emptyText: '还没有目标。',
    cached: false, computedAt: '2026-11-18T07:20:00Z', maxAgeSec: 60,
    trees: [{ role: 'art://r1', roleName: '岗位甲', nodes }],
  };
}
const API_NODES = [
  { ref: 'art://o1', name: '目标甲', code: 'O1', short: '甲', level: 0, parent: null, order: 1,
    summaries: { doing: 1, blocked: 1, paused: 0, today: 2, hasItems: true },
    children: [
      { ref: 'art://kr1', name: '结果一', code: 'KR1', level: 1, parent: 'art://o1', order: 1, children: [],
        summaries: { doing: 1, blocked: 1, paused: 0, today: 2, hasItems: true } },
      { ref: 'art://kr2', name: '结果二', code: 'KR2', level: 1, parent: 'art://o1', order: 2, children: [],
        summaries: { doing: 0, blocked: 0, paused: 0, today: 0, hasItems: false } },
    ] },
];

test('okr-tree 请求通用 /structure（shape=okr + page/role 范围 + summaries）', () => {
  const sq = B.structureQuery({ type: 'okr-tree' }, { ref: 'art://r1' }, { boardRef: 'page://agent' });
  const q = new URLSearchParams(sq.qs);
  assert.equal(q.get('shape'), 'okr');
  assert.equal(q.get('page'), 'page://agent');
  assert.equal(q.get('role'), 'art://r1');
  assert.equal(q.get('summaries'), '1');
  assert.equal(q.get('maxAgeSec'), '60');
  assert.equal(q.get('refresh'), null, '平时不强制重算');
  const custom = B.structureQuery({ type: 'structure-tree', shape: 'custom', classes: { container: '主题', node: '里程碑' }, maxAgeSec: 120, scope: { root: 'art://th' } },
    { ref: 'art://r1' }, { boardRef: 'page://agent' });
  const cq = new URLSearchParams(custom.qs);
  assert.equal(cq.get('shape'), 'custom');
  assert.equal(cq.get('root'), 'art://th');
  assert.equal(cq.get('maxAgeSec'), '120');
  assert.deepEqual(JSON.parse(cq.get('classes')), { container: '主题', node: '里程碑' });
});

test('树按 API trees 画：标题/提示来自 shapeLabel/hint，KR 标签来自 summaries', () => {
  const sq = B.structureQuery({ type: 'okr-tree' }, { ref: 'art://r1' }, { boardRef: 'page://agent' });
  const html = B.structureTreeHtml({ data: okrResp(API_NODES) }, sq, { type: 'okr-tree' });
  assert.match(html, /<h3 id="tree-heading">OKR 树<\/h3>/);
  assert.match(html, /点目标看挂在上面的事/);
  assert.match(html, /O1 目标甲/);
  assert.match(html, /data-objective="art:\/\/kr1 art:\/\/kr2"/);
  assert.match(html, /<button type="button" class="tree-kr" data-kr="art:\/\/kr1">/, '有挂载 → 可点');
  assert.match(html, /<div class="tree-kr"><span class="tree-kr-code">KR2/, '无挂载 → 不可点');
  assert.match(html, /现在在做/);
  assert.match(html, /阻塞中/);
  assert.doesNotMatch(html, /已暂停/);
  assert.match(html, /今日 2 条/);
});

test('标题随 shape 走，不写死 OKR', () => {
  const sq = B.structureQuery({ type: 'structure-tree', shape: 'kpi' }, { ref: 'art://r1' }, { boardRef: 'p' });
  const resp = Object.assign(okrResp(API_NODES), { shape: 'kpi', shapeLabel: 'KPI', hint: '点指标看挂在上面的事', emptyText: '还没有这类结构（KPI）。' });
  const html = B.structureTreeHtml({ data: resp }, sq, { type: 'structure-tree' });
  assert.match(html, /<h3 id="tree-heading">KPI<\/h3>/);
  assert.match(html, /data-shape="kpi"/);
  assert.doesNotMatch(html, /OKR/);
  assert.match(html, /tree-o"/);
});

test('空树不渲染整块：任何 shape 都不留标题 + emptyText 空框', () => {
  for (const shape of ['okr', 'kpi', 'todo', 'custom']) {
    const sq = B.structureQuery({ type: 'structure-tree', shape }, { ref: 'art://r1' }, { boardRef: 'p' });
    const resp = Object.assign(okrResp([]), { shape, shapeLabel: 'KPI', emptyText: '还没有这类结构（KPI）。' });
    for (const data of [resp, Object.assign({}, resp, { trees: [] })]) {
      const html = B.structureTreeHtml({ data }, sq, { type: 'structure-tree', shape });
      assert.equal(html, '', shape);
      assert.doesNotMatch(html, /structure-tree|tree-o|<h3>KPI<\/h3>|还没有这类结构/);
    }
  }
});

test('请求还在路上（没有 data 也没有 error）：不先闪空框', () => {
  const sq = B.structureQuery({ type: 'okr-tree' }, { ref: 'art://r1' }, { boardRef: 'p' });
  assert.equal(B.structureTreeHtml({ data: null, error: '', pending: true }, sq, { type: 'okr-tree' }), '');
  assert.equal(B.structureTreeHtml(undefined, sq, { type: 'okr-tree' }), '');
});

test('只画请求岗位的那棵树', () => {
  const sq = B.structureQuery({ type: 'okr-tree' }, { ref: 'art://r2' }, { boardRef: 'p' });
  const html = B.structureTreeHtml({ data: okrResp(API_NODES) }, sq, { type: 'okr-tree' });
  assert.doesNotMatch(html, /目标甲/);
  assert.equal(html, '', '请求岗位没有节点 → 整块不渲染');
});

test('接口失败给可见说明，不退回前端扫店', () => {
  const sq = B.structureQuery({ type: 'okr-tree' }, { ref: 'art://r1' }, { boardRef: 'p' });
  const html = B.structureTreeHtml({ data: null, error: 'HTTP 404' }, sq, { type: 'okr-tree' });
  assert.match(html, /role="alert"/);
  assert.match(html, /结构接口没接上/);
  assert.match(html, /HTTP 404/);
  assert.doesNotMatch(html, /tree-o"/);
});

test('刷新失败：有旧节点先画树再附说明；旧数据也没节点仍要可见报错', () => {
  const sq = B.structureQuery({ type: 'okr-tree' }, { ref: 'art://r1' }, { boardRef: 'p' });
  const withTree = B.structureTreeHtml({ data: okrResp(API_NODES), error: 'HTTP 502' }, sq, { type: 'okr-tree' });
  assert.match(withTree, /O1 目标甲/);
  assert.match(withTree, /结构刷新失败.*HTTP 502/);
  assert.ok(withTree.indexOf('目标甲') < withTree.indexOf('结构刷新失败'));
  const empty = B.structureTreeHtml({ data: okrResp([]), error: 'HTTP 502' }, sq, { type: 'okr-tree' });
  assert.match(empty, /class="panel structure-tree"/);
  assert.match(empty, /role="alert"/);
  assert.match(empty, /HTTP 502/);
  assert.doesNotMatch(empty, /还没有目标/);
});

test('board.js 不再用 role.objectives 画树', () => {
  const src = fs.readFileSync(path.join(UI, 'board.js'), 'utf8');
  assert.ok(!/function okrTree/.test(src), '旧的前端拼树函数已移除');
  const treeSrc = src.slice(src.indexOf('function structureTreeHtml'), src.indexOf('function gantt('));
  assert.ok(!treeSrc.includes('objectives'), '树渲染不读 buildModel 的 objectives');
});

test('ensureStructure：maxAge 内只请求一次；到期重取；店变了才带 refresh=1', async () => {
  const calls = [];
  B._setApi({ get: (p) => { calls.push(p); return Promise.resolve(okrResp(API_NODES)); } });
  B._setModel(null); // 无模型时不触发重绘
  B._structCache.clear();
  const sq = B.structureQuery({ type: 'okr-tree' }, { ref: 'art://r1' }, { boardRef: 'p' });
  const e = B.ensureStructure(sq);
  assert.equal(calls.length, 1);
  assert.ok(!calls[0].includes('refresh=1'));
  B.ensureStructure(sq); // 还在路上：不重复请求
  await new Promise((r) => setImmediate(r));
  assert.equal(e.data.shapeLabel, 'OKR 树');
  for (let i = 0; i < 5; i += 1) B.ensureStructure(sq); // 每 5 秒的重绘：不重算
  assert.equal(calls.length, 1);
  e.at = Date.now() - 61 * 1000; // 到期
  B.ensureStructure(sq);
  assert.equal(calls.length, 2);
  assert.ok(!calls[1].includes('refresh=1'), '到期只重取，由服务端按店 mtime 决定');
  await new Promise((r) => setImmediate(r));
  B.invalidateStructures(); // artifacts 签名变了
  B.ensureStructure(sq);
  assert.equal(calls.length, 3);
  assert.ok(calls[2].endsWith('&refresh=1'));
  await new Promise((r) => setImmediate(r));
  B._setApi(null);
  B._structCache.clear();
});

test('结构提议写入的 structure-tree：emptyText 交给 /structure；空树整块不渲染，不报错、不编节点', () => {
  const part = { type: 'structure-tree', shape: 'custom', classes: { container: '结构', node: '结构节点' }, label: '结构', emptyText: '这段对话里没有需要长期摆出来的结构。', maxAgeSec: 60 };
  const sq = B.structureQuery(part, { ref: 'art://r1' }, { boardRef: 'page://structure-case-empty' });
  const q = new URLSearchParams(sq.qs);
  assert.equal(q.get('emptyText'), part.emptyText);
  assert.equal(q.get('label'), '结构');
  const resp = { ok: true, shape: 'custom', shapeLabel: '结构', hint: '', emptyText: part.emptyText, trees: [{ role: 'art://r1', roleName: '甲', nodes: [] }] };
  const html = B.structureTreeHtml({ data: resp }, sq, part);
  assert.equal(html, '');
});

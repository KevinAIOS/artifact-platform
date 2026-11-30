// node --test tests/test_lamp.js
// 通用夹具（不含任何真实岗位名 / bot id）。测试记录灯规则，不为测试改规则。
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');

const L = require(path.join(__dirname, '..', 'agent', 'lamp.js'));

const doing = (title) => ({ title, status: 'doing' });
const blocked = (title, who, condition) => ({ title, status: 'blocked', blocker: { who, condition } });
const paused = (title) => ({ title, status: 'paused', pauseReason: '等排期' });
const done = (title) => ({ title, status: 'done', end: '10:00' });
const role = (runState, items) => ({ name: '岗位甲', runState, items });

// 看板的「正在做」列 + 阻塞事由行（与 board.js renderOverview 同口径，只读任务）。
function nowColumn(r) {
  const lamp = L.computeLamp(r);
  const doings = L.listDoings(r);
  const b = L.openItems(r, 'blocked')[0];
  return { lamp, doings: doings.map((d) => d.title), blockerLine: b ? b.blocker.condition : null, detail: L.nowDoingText(doings, lamp) };
}

test('working + 没有进行中 → green；正在做留空，不把「空转」写成工作', () => {
  const c = nowColumn(role('working', [done('写周报')]));
  assert.equal(c.lamp, 'green');
  assert.deepEqual(c.doings, []);
  assert.equal(c.detail, '—');
  assert.ok(!c.detail.includes('空转'));
});

test('idle + 未结束进行中 → red（实时 idle 胜过残留进行中；不编完成）', () => {
  const r = role('idle', [doing('整理需求')]);
  const c = nowColumn(r);
  assert.equal(c.lamp, 'red');
  assert.deepEqual(c.doings, ['整理需求']);
  assert.equal(r.items[0].status, 'doing', '看板只读，不改任务状态');
  assert.ok(!r.items[0].end);
});

test('blocked + working → yellow；正在做仍列进行中 + 阻塞事由（窗口不覆盖黄）', () => {
  const c = nowColumn(role('working', [doing('接口联调'), blocked('上线', '审批人', '等审批通过')]));
  assert.equal(c.lamp, 'yellow');
  assert.deepEqual(c.doings, ['接口联调']);
  assert.equal(c.blockerLine, '等审批通过');
});

test('needs_input、没有阻塞 → red；不编事由', () => {
  const c = nowColumn(role('needs_input', [doing('写方案')]));
  assert.equal(c.lamp, 'red');
  assert.equal(c.blockerLine, null);
});

test('needs_input + blocked → yellow（阻塞优先）', () => {
  assert.equal(L.computeLamp(role('needs_input', [blocked('发布', '甲', '等甲确认')])), 'yellow');
});

test('无 runState + 进行中 → green（回退到任务）', () => {
  assert.equal(L.computeLamp(role('', [doing('做 A')])), 'green');
  assert.equal(L.computeLamp({ items: [doing('做 A')] }), 'green');
});

test('无 runState + 没有进行中 → red', () => {
  assert.equal(L.computeLamp(role('', [done('做完的')])), 'red');
  assert.equal(L.computeLamp(role('', [])), 'red');
  assert.equal(L.nowDoingText([], 'red'), '— 空转');
});

test('无 runState + 暂停（无阻塞）→ paused', () => {
  assert.equal(L.computeLamp(role('', [paused('调研')])), 'paused');
});

test('无 runState + 阻塞 → yellow', () => {
  assert.equal(L.computeLamp(role('', [blocked('部署', '乙', '等乙给权限')])), 'yellow');
});

test('多条未结束进行中一起列出', () => {
  const c = nowColumn(role('working', [doing('任务一'), done('早上的'), doing('任务二'), doing('任务三')]));
  assert.equal(c.lamp, 'green');
  assert.deepEqual(c.doings, ['任务一', '任务二', '任务三']);
  assert.equal(L.nowDoingText(L.listDoings(role('working', [doing('任务一'), doing('任务二')])), 'green', '<br>'), '任务一<br>任务二');
});

test('working + 暂停（无阻塞）→ green（working 在 paused 前判）', () => {
  assert.equal(L.computeLamp(role('working', [paused('调研')])), 'green');
});

test('idle + 暂停（无阻塞）→ paused（paused 在 idle 前判）', () => {
  assert.equal(L.computeLamp(role('idle', [paused('调研')])), 'paused');
});

test('已结束的阻塞/进行中不算', () => {
  assert.equal(L.computeLamp(role('', [{ title: 'x', status: 'blocked', end: '09:00', blocker: { who: 'a', condition: 'b' } }])), 'red');
  assert.equal(L.computeLamp(role('', [{ title: 'x', status: 'doing', end: '09:00' }])), 'red');
});

test('状态过期/缺失 → runState 当空（回退），并给出非实时提示', () => {
  const bot = { id: 'bot-1', runState: 'idle' };
  for (const payload of [
    { ok: true, statusConnected: false, statusKind: 'stale', bots: [bot] },
    { ok: true, statusConnected: false, statusKind: 'missing', bots: [bot] },
    { ok: true, statusConnected: false, statusKind: 'waiting_remote', bots: [bot] },
    { ok: true, bots: [bot] }, // 没有 statusConnected 字段：不当实时
    null,
  ]) {
    assert.equal(L.effectiveRunState(payload, bot), '');
    const n = L.statusNotice(payload);
    assert.equal(n.live, false);
    assert.match(n.text, /不代表实时窗口/);
  }
  // 昨天的 idle 不能把有进行中的岗位涂红
  const r = role(L.effectiveRunState({ statusConnected: false, bots: [bot] }, bot), [doing('做 A')]);
  assert.equal(L.computeLamp(r), 'green');
});

test('working 且没有进行中：只有新鲜的 working 才绿', () => {
  const bot = { id: 'b', runState: 'working' };
  const fresh = { statusConnected: true, statusKind: 'live', bots: [bot] };
  const stale = { statusConnected: false, statusKind: 'stale', bots: [bot] };
  assert.equal(L.computeLamp(role(L.effectiveRunState(fresh, bot), [])), 'green');
  assert.equal(L.computeLamp(role(L.effectiveRunState(stale, bot), [])), 'red');
});

test('提示区分：状态流过期 / 等待远端上报 / 监视主机没有 grokbot / 未连接窗口 / 实时', () => {
  assert.match(L.statusNotice({ statusConnected: false, statusKind: 'stale' }).text, /窗口状态流未连接或已过期/);
  assert.match(L.statusNotice({ statusConnected: false, statusKind: 'missing' }).text, /窗口状态流未连接或已过期/);
  const st = L.statusNotice({ statusConnected: false, statusKind: 'stale', statusOriginHost: 'host-b' }).text;
  assert.match(st, /已过期/);
  assert.match(st, /来自 host-b/);

  const wr = L.statusNotice({ statusConnected: false, statusKind: 'waiting_remote', bots: [] });
  assert.equal(wr.live, false);
  assert.equal(wr.kind, 'waiting_remote');
  assert.match(wr.text, /窗口状态未连接/);
  assert.match(wr.text, /等运行 Grok Bot 的机器上报状态/);
  assert.match(wr.text, /--publish/);

  const ng = L.statusNotice({ statusConnected: false, statusKind: 'no_grokbot', statusOriginHost: 'host-b' }).text;
  assert.match(ng, /监视进程所在主机 host-b 上找不到 grokbot CLI/);
  assert.match(ng, /不代表 Grok Bot 应用没在运行/);

  const na = L.statusNotice({ statusConnected: false, statusKind: 'not_attached', statusOriginHost: 'host-b' }).text;
  assert.match(na, /未连接到 Grok Bot 窗口/);
  assert.match(na, /显式执行 grokbot launch/);
  assert.match(na, /平台不会自动 launch/);
  assert.match(na, /来自 host-b/);
  assert.doesNotMatch(na, /没有 grokbot|找不到 grokbot/);

  for (const kind of ['waiting_remote', 'no_grokbot', 'not_attached', 'stale', 'missing', 'stopped', 'error', 'unreachable']) {
    const t = L.statusNotice({ statusConnected: false, statusKind: kind }).text;
    assert.ok(!t.includes('本机没有 grokbot'), kind);
    assert.ok(!t.includes('本机先运行'), kind);
    assert.match(t, /不代表实时窗口/, kind);
  }

  const live = L.statusNotice({ statusConnected: true, statusKind: 'live' });
  assert.equal(live.live, true);
  assert.equal(live.text, '窗口状态实时');
  const liveR = L.statusNotice({ statusConnected: true, statusKind: 'live', statusOrigin: 'remote', statusOriginHost: 'host-b' });
  assert.equal(liveR.text, '窗口状态实时（来自 host-b）');
  assert.equal(liveR.host, 'host-b');
  assert.equal(L.statusNotice(null, { loading: true }).kind, 'loading');
});

test('waiting_remote：即便 bot 上残留 runState，也当空回退到任务', () => {
  const bot = { id: 'bot-1', runState: 'working' };
  const p = { ok: true, statusConnected: false, statusKind: 'waiting_remote', bots: [bot] };
  assert.equal(L.effectiveRunState(p, bot), '');
  assert.equal(L.computeLamp(role(L.effectiveRunState(p, bot), [])), 'red');
  assert.equal(L.computeLamp(role(L.effectiveRunState(p, bot), [doing('做 A')])), 'green');
});

test('图例文案', () => {
  assert.equal(L.LEGEND, '绿＝窗口在工作；黄＝任务阻塞；红＝停住或空转');
});

test('浏览器全局：设置 globalThis.ARTIFACT_LAMP', () => {
  assert.equal(globalThis.ARTIFACT_LAMP, L);
});

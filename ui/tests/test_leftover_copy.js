// node --test tests/test_leftover_copy.js
// 静态守门：岗位空行／空版块给可点的回全部类入口（不再写「用顶部一句话」）；全部类不再写 catalog-sub 那句、不再渲染每块板的 why 提示行；
// 两个输入框的安装提示是同一句；改过的文件不残留旧缓存戳。
// 2026-11-24 收口后，主面板页默认 202611240600；全部类 index.html 与业务页 page.html 为 202611250602。
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const UI = path.join(__dirname, '..');
const read = (f) => fs.readFileSync(path.join(UI, f), 'utf8');
const INSTALL_TIP = '这台跑面板接口的机器上还没有可派发的助手。请先在这台机器上安装 harness，再发送。没有改发给别的助手。';

test('岗位空行／空版块：可点回全部类，没有 Avery／MCP 示例或「用顶部一句话」', () => {
  const src = read('agent/board.js');
  assert.ok(src.includes('还没有岗位。<a href="index.html#classes">回全部类</a>说一句话。'));
  assert.ok(src.includes('这一页没有版块了。<a href="index.html#classes">回全部类</a>说一句话。'));
  assert.doesNotMatch(src, /用顶部一句话/);
  assert.doesNotMatch(src, /Avery/);
  assert.doesNotMatch(src, /给这个看板加上岗位/);
  assert.match(read('page.js'), /这页还是空的。<a href="index.html#classes">回全部类<\/a>说一句话。/);
  assert.match(read('page.html'), /agent\/board\.js\?v=202611250602/);
});

test('全部类：不写 catalog-sub 旧句，不渲染 strip-label why', () => {
  const src = read('classes-live.js');
  assert.doesNotMatch(src, /下面的板子按店里实际有的属性选出/);
  assert.doesNotMatch(src, /店里现有 "/);
  assert.doesNotMatch(src, /strip-label/);
  assert.doesNotMatch(src, /b\.why/);
  for (const t of ['阻塞事由', '信号读数', '任务状态', '最近复核', '没读到店里的数据']) assert.ok(src.includes(t), t);
  assert.match(read('index.html'), /<h1>全部类<\/h1>/);
});

test('安装提示：app.js 与 classes-empty.js 同一句，与服务端常量相同', () => {
  const py = fs.readFileSync(path.join(__dirname, '..', '..', 'harness_dispatch.py'), 'utf8');
  assert.ok(py.includes('"' + INSTALL_TIP + '"'));
  assert.ok(read('app.js').includes('"' + INSTALL_TIP + '"'));
  assert.ok(read('classes-empty.js').includes('"' + INSTALL_TIP + '"'));
  assert.doesNotMatch(read('app.js') + read('classes-empty.js'), /Claude Code／Codex/);
});

test('改过的页面不残留 202611230900', () => {
  for (const f of ['index.html', 'page.html', 'classes-empty.js', 'artifacts.html', 'overview.html', 'overview-ledger.html',
    'register-artifact.html', 'register-class.html', 'register-signal.html', 'signal.html', 'bots.html', 'agent/index.html']) {
    assert.doesNotMatch(read(f), /202611230900/, f);
  }
});

test('窗口状态横幅不渲染；改过的页面不残留 202611231100', () => {
  assert.doesNotMatch(read('agent/board.js'), /statusNoteHtml|ab-note|窗口状态流断开或过期时/);
  assert.doesNotMatch(read('bots.js'), /bots-status-warn|运行状态实时（grokbot-bridge）/);
  assert.doesNotMatch(read('bots.html'), /bots-status-warn/);
  for (const f of ['page.html', 'index.html', 'bots.html']) assert.doesNotMatch(read(f), /202611231100/, f);
  assert.match(read('page.html'), /agent\/styles\.css\?v=202611250602/);
  assert.match(read('bots.html'), /bots\.js\?v=202611240600/);
});

test('空态时机（t435）：index.html 与 boot-live-bind 引用不残留 202611231200；占位是锁定句', () => {
  for (const f of ['index.html', 'page.html', 'artifacts.html', 'bots.html']) assert.doesNotMatch(read(f), /2026111(0|1|2)\d{2,4}\b|202611231[01]00/, f);
  for (const f of fs.readdirSync(UI).filter((x) => x.endsWith('.html')).concat(['agent/index.html'])) {
    const m = read(f).match(/boot-live-bind\.js\?v=(\d+)/);
    if (m) assert.equal(m[1], (f === 'index.html' || f === 'page.html') ? '202611250602' : '202611240600', f);
  }
  const ce = read('classes-empty.js');
  assert.ok(ce.includes('"@你有的harness，想把哪些进展放到这块看板上"'));
  assert.doesNotMatch(ce, /说一句你在做什么，助手帮你搭出这样一块板/);
  assert.doesNotMatch(ce, /默认交给本机第一个能派发的助手，也可 @ 指定/);
});

test('UI→API 绑定规则：8766→8770、8866→8870、其他 +4；?api= 只在本页覆盖', () => {
  const vm = require('node:vm');
  const src = read('boot-live-bind.js');
  const run = (loc) => {
    const ctx = { window: {}, location: loc, URLSearchParams };
    vm.createContext(ctx); vm.runInContext(src, ctx); return ctx.window;
  };
  assert.equal(run({ hostname: '192.0.2.10', port: '8766', protocol: 'http:', search: '' }).ARTIFACT_API, 'http://192.0.2.10:8770');
  assert.equal(run({ hostname: '192.0.2.10', port: '8866', protocol: 'http:', search: '' }).ARTIFACT_API, 'http://192.0.2.10:8870');
  assert.equal(run({ hostname: 'h', port: '9000', protocol: 'http:', search: '' }).ARTIFACT_API, 'http://h:9004');
  const o = run({ hostname: 'h', port: '8866', protocol: 'http:', search: '?api=http://x:1234/' });
  assert.equal(o.ARTIFACT_API, 'http://x:1234');
  assert.equal(o.ARTIFACT_API_SOURCE, 'query');
  assert.doesNotMatch(src, /localStorage|sessionStorage/);
});

test('官方首页（t435）：不再是带常驻输入框的 Artifact 列表；API 绑定走同一条规则（8766→8770）', () => {
  const html = read('index.html');
  assert.doesNotMatch(html, /一句话交给本机 harness （默认 Claude，可 @Codex）/);
  assert.doesNotMatch(html, /id="artifact-rows"|id="utter-form"/); // 输入框由 classes-empty.js 挂到 #catalog-compose
  assert.match(html, /id="catalog-compose"/);
  assert.match(html, /boot-live-bind\.js\?v=202611250602/);
  for (const f of ['index.html', 'page.html', 'artifacts.html', 'bots.html', 'overview.html', 'signal.html'])
    { const h = read(f), b = h.indexOf('boot-live-bind.js'), n = h.indexOf('nav.js'); assert.ok(b >= 0, f); if (n >= 0) assert.ok(b < n, f + ': boot before nav'); }
  assert.doesNotMatch(read('boot-live-bind.js'), /":8870"|\+ ":8870"/);
});

test('2026-11-24：现网输入框占位不写死「默认 Claude，可 @Codex」；主面板页本地脚本戳统一', () => {
  for (const f of ['page.html', 'index.html', 'classes-empty.js', 'app.js', 'compose-help.js']) {
    assert.doesNotMatch(read(f), /默认 Claude|可 @Codex|默认 Claude Code/, f);
  }
  assert.match(read('page.html'), /placeholder="对这一页说一句话，交给扫描到的第一个可派发助手（@ 可换）"/);
  for (const f of ['index.html', 'page.html', 'artifacts.html', 'bots.html', 'overview.html', 'overview-ledger.html',
    'register-artifact.html', 'register-class.html', 'register-signal.html', 'signal.html']) {
    const stamps = [...read(f).matchAll(/\.(?:js|css)\?v=(\d+)/g)].map((m) => m[1]);
    assert.ok(stamps.length, f);
    const expect = (f === 'index.html' || f === 'page.html') ? '202611250602' : '202611240600';
    assert.deepEqual([...new Set(stamps)], [expect], f);
  }
});

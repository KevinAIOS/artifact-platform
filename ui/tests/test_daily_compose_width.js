// node --test tests/test_daily_compose_width.js
// 日常全部类输入框与目录主列同宽左右对齐；空态浮层宽度规则保持原样。
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const UI = path.join(__dirname, '..');
const read = (f) => fs.readFileSync(path.join(UI, f), 'utf8');

function ruleBlock(css, selector) {
  const re = new RegExp(selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\s*\\{([^}]*)\\}', 'm');
  const m = css.match(re);
  assert.ok(m, 'missing rule ' + selector);
  return m[1];
}

test('日常输入框跟 .catalog main 同一内容列，不再收窄到 760px', () => {
  const live = read('classes-live.css');
  const main = ruleBlock(live, '.catalog main');
  assert.match(main, /max-width:\s*1080px/);
  const daily = ruleBlock(live, 'body.catalog:not(.catalog-empty) #catalog-compose .catalog-compose');
  assert.doesNotMatch(daily, /max-width:\s*760px/);
  assert.match(daily, /max-width:\s*none/);
  assert.match(daily, /width:\s*100%/);
  assert.match(daily, /box-sizing:\s*border-box/);
  assert.match(daily, /min-width:\s*0/);
  // 选择器必须把空态排除在外，避免改到浮层
  assert.match(live, /body\.catalog:not\(\.catalog-empty\) #catalog-compose \.catalog-compose/);
});

test('空态浮层宽度规则未改（仍是 680px / 100vw-32px，限定 body.catalog-empty）', () => {
  const empty = read('classes-empty.css');
  const dialog = ruleBlock(empty, 'body.catalog-empty .ce-dialog');
  assert.match(dialog, /width:\s*min\(680px,\s*calc\(100vw - 32px\)\)/);
  assert.match(dialog, /position:\s*fixed/);
  assert.match(empty, /body\.catalog-empty main#classes\s*\{\s*max-width:\s*none/);
  assert.doesNotMatch(empty, /body\.catalog:not\(\.catalog-empty\)/);
});

test('窄屏：输入行可收缩，不会被固定宽度撑出主列', () => {
  const style = read('style.css');
  // 输入 flex:1 且 min-width:0，主列有 20px 内边距；375 宽视口下内容区 < 主列上限，100% 不会溢出
  assert.match(style, /\.talk input\s*\{[^}]*min-width:\s*0/);
  assert.match(style, /\.utter-field\s*\{[^}]*min-width:\s*0/);
  const main = ruleBlock(style, 'main');
  assert.match(main, /max-width:\s*1080px/);
  assert.match(main, /padding:\s*32px 20px 64px/);
  const contentAt375 = 375 - 20 * 2;
  assert.ok(contentAt375 > 0 && contentAt375 < 1080);
});

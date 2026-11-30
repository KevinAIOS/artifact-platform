/* 灯规则原语（平台级，任何部署、任何用户通用）。
 *
 * 浏览器：<script src="agent/lamp.js"> 后得到 window.ARTIFACT_LAMP。
 * Node：  const L = require('./lamp.js')（测试用，见 tests/test_lamp.js）。
 * 纯函数，不读网络、不写店、不改任务状态。看板只读：窗口状态只用来佐证「在不在干活」。
 *
 * 规则（锁定，勿改分支顺序）：
 *  1 有未结束阻塞任务 → yellow（事由只来自任务；窗口 working/needs_input/idle 都不覆盖）
 *  2 窗口 working → green（没有进行中任务也绿，正在做留空，不编内容）
 *  3 有未结束暂停 → paused
 *  4 窗口 idle / needs_input → red（needs_input 算停住，不黄、不编事由）
 *  5 runState 空（状态流没接上 / 等待远端上报 waiting_remote / 过期 / 断开）→ 回退到任务：进行中 green，否则 red
 *    （暂停已在 3 处理）
 *
 * 「正在做 / 最近完成 / 黄灯事由」只来自 class=任务 的 Artifact；窗口永远不编事由、不编完成。
 * runState 只有在状态流「新鲜且已连接」时才生效：见 effectiveRunState / statusNotice。
 */
(function (root, factory) {
  'use strict';
  const api = factory();
  if (typeof module === 'object' && module && module.exports) module.exports = api;
  if (root) root.ARTIFACT_LAMP = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const LEGEND = '绿＝窗口在工作；黄＝任务阻塞；红＝停住或空转';
  const FALLBACK_TAIL = '绿灯/红灯按任务回退，不代表实时窗口。';

  /** 角色下状态为 st 且没有结束时间的任务（保持原顺序）。 */
  function openItems(role, st) {
    return ((role && role.items) || []).filter((i) => i && i.status === st && !i.end);
  }
  function hasOpen(role, st) { return openItems(role, st).length > 0; }

  // 锁定规则（与 t336 board.js 的 computeLamp 同分支、同返回值）。
  function computeLamp(role) {
    const items = (role && role.items) || [];
    const open = (st) => items.some((i) => i.status === st && !i.end);
    if (open('blocked')) return 'yellow';
    const rs = (role && role.runState) || '';
    if (rs === 'working') return 'green';
    if (open('paused')) return 'paused';
    if (rs === 'idle' || rs === 'needs_input') return 'red';
    if (!rs && open('doing')) return 'green';
    return 'red';
  }

  /** 所有未结束的进行中任务（一起列出，不只取第一条）。 */
  function listDoings(role) { return openItems(role, 'doing'); }

  /**
   * 岗位页「现在正在做」的文字。
   * 有进行中：全部标题用 sep 连起来；没有：只有红灯才写「— 空转」，否则「—」。
   * 不把「空转」当成工作内容写进去；窗口 working 但没有进行中 → 「—」。
   */
  function nowDoingText(doings, lamp, sep) {
    const list = (doings || []).map((d) => (d && (d.title != null ? d.title : d.name)) || '').filter(Boolean);
    if (list.length) return list.join(sep == null ? '、' : sep);
    return lamp === 'red' ? '— 空转' : '—';
  }

  /** 状态流是否「新鲜且已连接」。只有这时窗口 runState 才可信。 */
  function isStatusLive(payload) {
    return !!(payload && payload.statusConnected === true);
  }

  /** 给某个 bot 的 runState：状态流不新鲜/没连上时一律当空（回退到任务），不用缓存里的旧 idle/working。 */
  function effectiveRunState(payload, bot) {
    if (!isStatusLive(payload) || !bot) return '';
    const rs = bot.runState || '';
    return rs === 'working' || rs === 'idle' || rs === 'needs_input' ? rs : '';
  }

  /** 状态来自哪台主机（看板主机和运行 Grok Bot 的主机可能不是同一台）。 */
  function statusHost(payload) {
    const h = payload && (payload.statusOriginHost || payload.originHost);
    return typeof h === 'string' && h.trim() ? h.trim() : '';
  }

  /**
   * 看板 / bot 页顶部的状态提示。
   * 返回 { live, kind, text, detail, host }：
   *  live=true 只在新鲜且已连接；其他情况 text 说清为什么灯是按任务回退的、状态来自哪台主机。
   *  kind: live | loading | unreachable | waiting_remote | stale | missing | stopped | no_grokbot | not_attached | error
   *  文案不说含糊的「本机」：说状态来自哪台主机，或者说窗口状态未连接。
   */
  function statusNotice(payload, opts) {
    opts = opts || {};
    if (opts.loading && !payload) return { live: false, kind: 'loading', text: '正在读取窗口状态…', detail: '', host: '' };
    if (!payload) {
      return { live: false, kind: 'unreachable', text: `连不上状态接口，${FALLBACK_TAIL}`, detail: '', host: '' };
    }
    const host = statusHost(payload);
    const from = host ? `（来自 ${host}）` : '';
    const detail = payload.statusNote || payload.error || '';
    if (isStatusLive(payload)) return { live: true, kind: 'live', text: `窗口状态实时${from}`, detail: '', host };
    const kind = payload.statusKind || (payload.ok === false && !payload.bots ? 'unreachable' : 'stale');
    let text;
    if (kind === 'waiting_remote') {
      text = `窗口状态未连接：看板在等运行 Grok Bot 的机器上报状态（在那台机器上运行 watch-status.py --publish 指向本看板 API）；${FALLBACK_TAIL}`;
    } else if (kind === 'no_grokbot') {
      text = `监视进程所在主机${host ? ' ' + host + ' ' : ''}上找不到 grokbot CLI（不代表 Grok Bot 应用没在运行），窗口状态未连接；${FALLBACK_TAIL}`;
    } else if (kind === 'not_attached') {
      text = `未连接到 Grok Bot 窗口${from}（需要在运行 Grok Bot 的那台机器上由操作者显式执行 grokbot launch；平台不会自动 launch）；${FALLBACK_TAIL}`;
    } else if (kind === 'stopped') {
      text = `状态监视进程已停止${from}，窗口状态未连接；${FALLBACK_TAIL}`;
    } else if (kind === 'error') {
      text = `窗口状态读取失败${from}；${FALLBACK_TAIL}`;
    } else if (kind === 'unreachable') {
      text = `连不上状态接口，${FALLBACK_TAIL}`;
    } else {
      text = `窗口状态流未连接或已过期${from}，${FALLBACK_TAIL}`;
    }
    return { live: false, kind, text, detail, host };
  }

  return {
    LEGEND,
    openItems,
    hasOpen,
    computeLamp,
    listDoings,
    nowDoingText,
    isStatusLive,
    effectiveRunState,
    statusHost,
    statusNotice,
  };
});

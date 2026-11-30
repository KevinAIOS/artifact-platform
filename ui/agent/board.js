/* 七岗目标活动看板（Page brick=agent-board）。
 * 数据全部走平台接口，不再 GET /artifacts 在前端扫店拼模型：
 *   page（parts／layout／bind／manager）← /pages（由 ../page.js 传入）
 *   总览、岗位页的正在做／最近完成／事由／日期条／时间线／任务明细 ← GET /work-items（class=任务；工作项不进主列）
 *   灯（服务端执行锁定的 lamp.js；状态流断开时静默按任务回退，不出提示）← GET /lamps
 *   审查台、最近复核 ← GET /reviews
 *   结构树 ← GET /structure（maxAgeSec；店签名变了才 refresh）
 * 接口失败给可见报错，不静默回退。页内只读展示；创建、改数据、删除走顶部 harness / 平台 MCP。
 * 不读 agent/data.js。由 ../page.js 调 window.AGENT_BOARD.mount(root, page, api)。
 */
(function () {
  'use strict';

  const DEFAULT_CLASSES = { role: '岗位', objective: '目标', kr: 'KR', item: '任务', review: '审查记录' };
  const DEFAULT_PARTS = [
    { id: 'overview', type: 'agent-overview', title: '总览' },
    { id: 'roles', type: 'agent-roles', title: '岗位页', parts: [{ type: 'okr-tree' }, { type: 'gantt' }, { type: 'items' }] },
    { id: 'review', type: 'agent-review', title: '审查台' },
  ];
  const SECTION_LABEL = { 'agent-overview': '总览', 'agent-roles': '岗位页', 'agent-review': '审查台' };
  const SUB_LABEL = { 'okr-tree': 'OKR 树', 'structure-tree': '结构树', gantt: '今日活动时间线（甘特）', items: '任务明细' };

  // ---------- 小工具 ----------
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
  const isTime = (t) => /^\d{1,2}:\d{2}$/.test(String(t || '').trim());
  const toMin = (t) => {
    if (!isTime(t)) return NaN;
    const [h, m] = String(t).trim().split(':').map(Number);
    return h * 60 + m;
  };
  const fromMin = (m) => `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
  const clock = (t) => String(t || '').replace(/^0(?=\d:)/, '');
  const slug = (s) => String(s || '').toLowerCase().replace(/[^a-z0-9一-龥]+/g, '-').replace(/^-|-$/g, '') || 'x';
  const rand = () => Math.random().toString(36).slice(2, 7);
  function duration(minutes) {
    if (!Number.isFinite(minutes) || minutes < 0) return '—';
    const m = minutes % 60;
    const hTotal = Math.floor(minutes / 60);
    const d = Math.floor(hTotal / 24);
    const h = hTotal % 24;
    const parts = [];
    if (d) parts.push(`${d} 天`);
    if (h) parts.push(`${h} 小时`);
    if (m && !d) parts.push(h ? `${m} 分` : `${m} 分钟`);
    else if (m && d && !h) parts.push(`${m} 分`);
    if (!parts.length) return '不到 1 分钟';
    return parts.join(' ');
  }
  const SHAPES = {
    circle: '<circle cx="8" cy="8" r="6.5" fill="currentColor"/>',
    ring: '<circle cx="8" cy="8" r="5.5" fill="none" stroke="currentColor" stroke-width="2"/>',
    triangle: '<path d="M8 1.2 15.4 14.6H.6Z" fill="currentColor" stroke="#6b4a00" stroke-width="1"/>',
    square: '<rect x="1.5" y="1.5" width="13" height="13" rx="1.5" fill="currentColor"/>',
    pause: '<rect x="3" y="2" width="3.6" height="12" rx="1" fill="currentColor"/><rect x="9.4" y="2" width="3.6" height="12" rx="1" fill="currentColor"/>',
    check: '<path d="M2 8.6 6.2 12.8 14 3.6" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>',
  };
  const glyph = (shape, cls) => `<svg class="glyph ${cls}" viewBox="0 0 16 16" aria-hidden="true">${SHAPES[shape]}</svg>`;
  const LAMPS = {
    green: { label: '在做', shape: 'circle' },
    yellow: { label: '阻塞', shape: 'triangle' },
    red: { label: '空转', shape: 'square' },
    paused: { label: '暂停', shape: 'pause' },
    none: { label: '未审查', shape: 'ring' },
  };
  const STATUSES = {
    done: { label: '完成', shape: 'check' },
    doing: { label: '进行中', shape: 'circle' },
    blocked: { label: '阻塞', shape: 'triangle' },
    paused: { label: '暂停', shape: 'pause' },
    idle: { label: '空转', shape: 'square' },
    unknown: { label: '状态未知', shape: 'ring' },
  };
  // 任务 status 闭合四值（中文）↔ 内部 key；旧英文值也能读。未知值不再默认成 doing。
  const STATUS_ALIAS = {
    '进行中': 'doing', doing: 'doing', 'in_progress': 'doing', 'in-progress': 'doing', active: 'doing', working: 'doing',
    '阻塞': 'blocked', blocked: 'blocked',
    '完成': 'done', '已完成': 'done', done: 'done', completed: 'done', complete: 'done',
    '暂停': 'paused', '已暂停': 'paused', paused: 'paused', pause: 'paused', 'on_hold': 'paused',
  };
  function normStatus(s) {
    const k = String(s == null ? '' : s).trim();
    return STATUS_ALIAS[k] || STATUS_ALIAS[k.toLowerCase()] || 'unknown';
  }
  const lampOf = (l) => (LAMPS[l] ? l : 'none');
  const lampGlyph = (lamp) => glyph(LAMPS[lampOf(lamp)].shape, `g-${lampOf(lamp)}`);
  const lampChip = (lamp) => `<span class="lamp" role="img" aria-label="${LAMPS[lampOf(lamp)].label}" title="${LAMPS[lampOf(lamp)].label}">${lampGlyph(lamp)}</span>`;
  const statusGlyph = (s) => glyph((STATUSES[s] || STATUSES.unknown).shape, `g-${STATUSES[s] ? s : 'unknown'}`);
  const statusLabel = (s) => (STATUSES[s] || STATUSES.unknown).label;

  // ---------- 接口 → 看板模型 ----------
  // 主列（正在做／最近完成／事由／日期条／时间线／明细）走 GET /work-items；灯走 GET /lamps；
  // 审查台走 GET /reviews；结构树走 GET /structure。看板不再 GET /artifacts 扫店拼模型，
  // 接口失败时给可见报错，不回退到前端扫店。
  function num(v, d) { const n = Number(v); return Number.isFinite(n) ? n : d; }

  function emptyModel(page) {
    const bind = page.bind || {};
    const st = page.state || {};
    return {
      page, boardRef: bind.board || page.reference,
      C: Object.assign({}, DEFAULT_CLASSES, bind.classes || {}),
      bindClasses: bind.classes && Object.keys(bind.classes).length ? bind.classes : null,
      roles: [], now: '', axis: { start: '09:00', end: '12:00' }, dateLabel: '', manager: st.manager || '',
      lastReviewAt: '',
      work: { data: null, error: '' }, lamps: { data: null, error: '' }, reviews: { data: null, error: '' },
      parts: Array.isArray(page.parts) && page.parts.length ? page.parts : DEFAULT_PARTS,
      columns: num((page.layout || {}).columns, 1),
    };
  }

  /** /work-items 的一条 → 渲染用条目（start/end 为当地钟点；end 为空 = 未结束）。 */
  function itemFromApi(x) {
    const status = STATUSES[x.status] && x.status !== 'idle' ? x.status : 'unknown';
    const kr = x.kr || null;
    return {
      ref: x.ref, id: x.ref, title: x.title || x.name || '', status,
      start: x.startClock || null, end: x.open ? null : (x.endClock || x.end || null),
      durationMin: Number.isFinite(x.durationMin) ? x.durationMin : null,
      kr: kr ? kr.ref : '', krText: kr ? (kr.label || (kr.missing ? '未知 KR' : '')) : '',
      summary: x.summary || '', result: x.result || statusLabel(status), nextStep: x.nextStep || '',
      pauseReason: status === 'paused' ? (x.pauseReason || '') : '',
      blocker: status === 'blocked' ? (x.blocker || { who: '', condition: '' }) : null,
    };
  }

  /** 把三条接口的最新结果合成 M.roles 等（只读，不算灯：灯来自 /lamps 的 lamp.js 结果）。 */
  function assemble() {
    const w = M.work.data;
    const l = M.lamps.data;
    const rv = M.reviews.data;
    const lampBy = new Map(((l && l.roles) || []).map((r) => [r.ref, r]));
    const latest = (rv && rv.latestByRole) || {};
    const roster = (w && w.roles) || (l && l.roles) || [];
    const items = ((w && w.items) || []).map((x) => Object.assign(itemFromApi(x), { role: x.role }));
    M.roles = roster.map((r) => {
      const lr = lampBy.get(r.ref) || null;
      return {
        ref: r.ref, name: r.name, title: r.title || '', order: r.order,
        idleFrom: isTime(r.idleFrom) ? r.idleFrom : null,
        botId: r.botId || '', botName: (lr && lr.botLiveName) || r.botName || '', harness: r.harness || '',
        items: items.filter((it) => it.role === r.ref),
        lamp: lr && lr.lamp ? lr.lamp : 'none',
        runState: (lr && lr.runState) || '',
        lastActivity: (lr && lr.lastActivity) || '',
        lastActivityMs: parseActivityMs(lr && lr.lastActivity),
        lampBasis: (lr && lr.basis) || '',
        lastReview: latest[r.ref] || null,
      };
    });
    if (w) {
      M.now = w.now; M.axis = w.axis; M.dateLabel = w.dateLabel || ''; M.manager = w.manager || M.manager;
    }
    M.lastReviewAt = (rv && (rv.lastReviewClock || rv.lastReviewAt)) || '';
  }

  // ---------- 渲染 ----------
  let M = null; // 当前模型
  let ROOT = null;
  let API = null;
  let route = null;

  const NOW = () => toMin(M.now);
  const AX0 = () => toMin(M.axis.start);
  const AX1 = () => Math.max(toMin(M.axis.end), AX0() + 30);
  const pct = (min) => Math.min(100, Math.max(0, ((min - AX0()) / (AX1() - AX0())) * 100));
  const itemStart = (it) => (it.start ? toMin(it.start) : NOW());
  const itemEnd = (it) => (it.end ? toMin(it.end) : NOW());
  // 「做了多久」是 /work-items 的 durationMin 字段；没有 start 时为空 → 「—」。
  const itemDur = (it) => (Number.isFinite(it.durationMin) ? duration(it.durationMin) : '—');
  const itemRange = (it) => `${it.start ? clock(it.start) : '?'}–${it.end ? clock(it.end) : '现在'}`;

  // KR 可读标签由 /work-items 给出（kr.label），前端不为标签扫店。
  function krLabel(it) {
    return (it && it.krText) || '未挂 KR';
  }

  function derive(role) {
    const items = role.items.slice().sort((a, b) => itemStart(a) - itemStart(b));
    const doings = items.filter((i) => i.status === 'doing' && !i.end);
    const blocked = items.find((i) => i.status === 'blocked' && !i.end) || null;
    const paused = items.find((i) => i.status === 'paused' && !i.end) || null;
    const dones = items.filter((i) => i.status === 'done');
    return {
      items, doings, blocked, paused,
      lastDone: dones[dones.length - 1] || null,
      idleMinutes: idleMinutesOf(role),
    };
  }

  function itemTip(it) {
    const lines = [it.title, `${itemRange(it)}（${itemDur(it)}）`,
      `结果：${statusLabel(it.status)}${it.result !== statusLabel(it.status) ? `，${it.result}` : ''}`,
      `挂：${krLabel(it)}`];
    if (it.blocker && it.status === 'blocked') lines.push(hasReason(it.blocker) ? `等 ${it.blocker.who || '?'} · 继续条件：${it.blocker.condition}` : NO_REASON);
    if (it.status === 'paused') lines.push(`已暂停 · 原因：${it.pauseReason || '未写原因'}`);
    return lines.join('\n');
  }
  const idleTip = (role, d) => `${clock(role.idleFrom)}–现在（${duration(d.idleMinutes)}）\n没有进行中的任务，也没有报告阻塞或暂停`;

  function storyLine(role, d) {
    let out = '';
    d.items.forEach((it, i) => {
      const prev = d.items[i - 1];
      if (it.status === 'blocked') {
        const joined = prev && prev.end && prev.end === it.start;
        out += joined ? ' → ' : (out ? '；' : '');
        if (!joined) out += `${clock(it.start)} 起 `;
        const { who, condition } = it.blocker || {};
        out += !who && !condition ? `阻塞（${NO_REASON}）`
          : String(condition || '').startsWith(who || '\u0000') ? `阻塞等待 ${condition}` : `阻塞等待 ${who || '?'}：${condition || ''}`;
      } else if (it.status === 'paused') {
        if (out) out += '；';
        out += `${clock(it.start) || '?'} 起 已暂停 ${it.title}${it.pauseReason ? `（${it.pauseReason}）` : ''}`;
      } else {
        if (out) out += '；';
        out += `${itemRange(it)} ${it.status === 'doing' ? '正在' : it.status === 'unknown' ? '［状态未知］' : ''}${it.title}`;
      }
    });
    if (showIdle(role)) out += `；${clock(role.idleFrom)}–现在 没有工作项（空转 ${duration(d.idleMinutes)}）`;
    return out || '还没有任务。';
  }

  // 事由只来自任务自身字段；两样都没写时如实说「没写」，不拿摘要补、不编。
  const NO_REASON = '没写等谁和继续条件';
  const hasReason = (b) => !!(b && (b.who || b.condition));
  function waitText({ who, condition }) {
    if (!who && !condition) return NO_REASON;
    who = who || '?'; condition = condition || '';
    const subject = M.manager && who === M.manager ? '你' : ` ${who} `;
    return condition.startsWith(who) ? `等${subject}${condition.slice(who.length).trim()}` : `等${subject.trimEnd()}：${condition}`;
  }

  function sections() { return M.parts.filter((p) => SECTION_LABEL[p.type]); }
  function rolesPart() { return M.parts.find((p) => p.type === 'agent-roles'); }


  function botApiBase() {
    try {
      if (window.REGISTRY && window.REGISTRY.apiBase) return String(window.REGISTRY.apiBase).replace(/\/$/, '');
    } catch (e) {}
    return String(window.ARTIFACT_API || 'http://127.0.0.1:8870').replace(/\/$/, '');
  }
  // 灯规则是平台原语，见 agent/lamp.js；灯由 GET /lamps 在服务端直接执行 lamp.js 算出，这里不留副本。
  // 绿/红跟窗口（仅在状态流新鲜且已连接时），黄和文案跟任务；看板只读，不据窗口改任务 status。
  const LAMP = window.ARTIFACT_LAMP;
  if (!LAMP) throw new Error('agent/lamp.js 没有先加载（window.ARTIFACT_LAMP 缺失）');
  const computeLamp = (role) => LAMP.computeLamp(role);
  const showIdle = (role) => role.lamp === 'red' && !!role.idleFrom;
  function parseActivityMs(v) {
    if (!v) return 0;
    const ms = Date.parse(v);
    return Number.isFinite(ms) ? ms : 0;
  }
  function idleMinutesOf(role) {
    // 红灯时长：用窗口最后一次活动时间算到现在（墙上时钟）；没有 lastActivity 才退回 idleFrom 到接口给的 now。
    if (role.lastActivityMs) {
      return Math.max(0, Math.floor((Date.now() - role.lastActivityMs) / 60000));
    }
    return role.idleFrom ? Math.max(0, NOW() - toMin(role.idleFrom)) : 0;
  }
  function bindNote(role, compact) {
    // 先不展示「已绑定」和文字状态，运行状态对到原来的红黄绿灯。
    return '';
  }

  // ---------- 取数：三条工作投影接口（快路径，5s 轮询 + 状态流触发） ----------
  function scopeQuery(extra) {
    const q = new URLSearchParams();
    q.set('page', M.boardRef);
    if (M.bindClasses) q.set('classes', JSON.stringify(M.bindClasses));
    Object.keys(extra || {}).forEach((k) => { if (extra[k] != null && extra[k] !== '') q.set(k, extra[k]); });
    return q.toString();
  }
  function workItemsPath(extra) { return '/work-items?' + scopeQuery(extra); }
  function lampsPath() { return '/lamps?' + scopeQuery(); }
  function reviewsPath() { return '/reviews?' + scopeQuery(); }
  const errText = (e) => (e && e.message) || String(e || '未知错误');

  let storeSig = '';
  function noteStoreSig(sig) {
    if (!sig) return;
    // 店签名真的变了才强制重算结构；平时结构树遵守 maxAgeSec，不跟工作条目绑死。
    if (storeSig && sig !== storeSig) invalidateStructures();
    storeSig = sig;
  }
  let inflight = null;
  let again = false;
  function refreshAll() {
    if (!API || !M) return Promise.resolve();
    if (inflight) { again = true; return inflight; }
    const model = M;
    const take = (slot) => [(data) => { slot.data = data; slot.error = ''; }, (e) => { slot.error = errText(e); }];
    const get = (path, slot) => API.get(path).then(...take(slot));
    inflight = Promise.all([
      get(workItemsPath(), model.work),
      get(lampsPath(), model.lamps),
      get(reviewsPath(), model.reviews),
    ]).then(() => {
      if (M !== model) return;
      model.loaded = true;
      if (model.work.data) noteStoreSig(model.work.data.storeSig);
      assemble();
      if (ROOT) render(false);
    }).then(() => {
      inflight = null;
      if (again) { again = false; return refreshAll(); }
      return undefined;
    });
    return inflight;
  }
  let liveStarted = false;
  function startStatusLive() {
    if (liveStarted) return;
    liveStarted = true;
    setInterval(refreshAll, 5000);
    try {
      const es = new EventSource(botApiBase() + '/grok-status/stream');
      es.onmessage = () => { refreshAll(); };
    } catch (e) {}
  }

  const alertBox = (cls, text) => `<section class="panel"><p class="muted small ${cls}" role="alert" style="padding:12px 20px">${text}</p></section>`;
  function apiErrorsHtml() {
    const out = [];
    if (M.work.error) {
      out.push(alertBox('work-error', M.work.data
        ? `工作条目刷新失败（/work-items），显示的是上次的结果：${esc(M.work.error)}`
        : `工作条目接口没接上（/work-items）：${esc(M.work.error)}。正在做、时间线、任务明细不在页面里自己扫店补。`));
    }
    if (M.lamps.error) {
      out.push(alertBox('lamp-error', M.lamps.data
        ? `灯刷新失败（/lamps），显示的是上次的灯：${esc(M.lamps.error)}`
        : `灯接口没接上（/lamps）：${esc(M.lamps.error)}。灯不在页面里自己算。`));
    }
    return out.join('');
  }

  function renderChrome() {
    const counts = { green: 0, yellow: 0, red: 0, paused: 0 };
    M.roles.forEach((r) => { if (counts[r.lamp] != null) counts[r.lamp] += 1; });
    const countLamps = ['green', 'yellow', 'red'].concat(counts.paused ? ['paused'] : []);
    const nowLabel = `<span class="tnum">${esc(clock(M.now))}</span>`;
    const dateLabel = M.dateLabel ? `<span>${esc(M.dateLabel)}</span>` : '';
    const tab = (href, inner, current, cls = '') => `<a class="tab ${cls}" href="${href}"${current ? ' aria-current="page"' : ''}>${inner}</a>`;
    const tabs = [];
    sections().forEach((sec, i) => {
      if (sec.type === 'agent-overview') tabs.push(tab('#/', esc(sec.title || '总览'), route.view === 'overview'));
      if (sec.type === 'agent-roles') {
        M.roles.forEach((r) => tabs.push(tab(`#/role/${encodeURIComponent(r.ref)}`,
          `${lampGlyph(r.lamp)}${esc(r.name)} <span class="muted">${esc(r.title)}</span>`,
          route.view === 'role' && route.role === r)));
      }
      if (sec.type === 'agent-review') tabs.push(tab('#/review', esc(sec.title || '审查台'), route.view === 'review', i === sections().length - 1 ? 'tab-end' : ''));
    });
    return `
      <div class="head">
        <div class="head-meta">
          <div class="counts">${countLamps.map((l) => `<span class="count">${lampChip(l)}<b>${counts[l]}</b></span>`).join('')}</div>
          <div>${dateLabel} ${nowLabel}</div>
        </div>
      </div>
      <nav class="subtabs" aria-label="切换视图">${tabs.join('')}</nav>`;
  }

  function miniTrack(role, d) {
    const seg = (start, end, status, tip, lane) =>
      `<div class="track-seg seg-${status} lane-${lane}" data-tip="${esc(tip)}" style="left:${pct(start)}%;width:${Math.max(pct(end) - pct(start), 0.8)}%"></div>`;
    const segs = d.items.map((it) => seg(itemStart(it), itemEnd(it), it.status, itemTip(it), it.status === 'blocked' || it.status === 'paused' ? 'wait' : 'work'));
    if (showIdle(role)) segs.push(seg(toMin(role.idleFrom), NOW(), 'idle', idleTip(role, d), 'wait'));
    return `<div class="track">${segs.join('')}<div class="track-now" style="left:${pct(NOW())}%"></div></div>`;
  }
  function trackAxis() {
    const ticks = [];
    for (let m = Math.ceil(AX0() / 60) * 60; m < AX1(); m += 60) ticks.push(`<span style="left:${pct(m)}%">${m / 60}</span>`);
    return `<div class="track-axis tnum">${ticks.join('')}</div>`;
  }
  function lampNote(role, d) {
    if (role.lamp === 'yellow' && d.blocked) {
      const { title, blocker } = d.blocked;
      const stuck = String(blocker.condition || '').includes(title) ? '' : `${esc(title)} · `;
      return `<div class="lamp-note">${esc(waitText(blocker))}</div><div class="row-sub">${stuck}已等 ${itemDur(d.blocked)}</div>`;
    }
    if (d.paused && !d.blocked) {
      const p = d.paused;
      return `<div class="lamp-note">已暂停：${esc(p.title)}</div><div class="row-sub">原因：${esc(p.pauseReason || '未写原因')}</div>`;
    }
    if (role.lamp === 'red' && d.doings.length) {
      // 窗口停住但任务仍标进行中：只说窗口停住，不编「完成」，也不说没有工作项。
      return `<div class="lamp-note">窗口停住${role.lastActivityMs ? ` ${duration(d.idleMinutes)}` : ''}</div><div class="row-sub">任务仍标进行中</div>`;
    }
    if (role.lamp === 'red') {
      return (role.lastActivityMs || role.idleFrom)
        ? `<div class="lamp-note">${duration(d.idleMinutes)}没有工作项</div>`
        : '<div class="lamp-note">没有工作项</div>';
    }
    return '';
  }
  function attentionOrder(a, b) {
    const rank = ({ role, d }) => {
      if (role.lamp === 'red') return 0;
      if (role.lamp !== 'yellow' || !d.blocked) return role.lamp === 'paused' ? 3 : role.lamp === 'none' ? 5 : 4;
      return d.blocked.blocker.who === M.manager ? 1 : 2;
    };
    const waited = ({ d }) => (d.blocked ? itemStart(d.blocked) : 0);
    return rank(a) - rank(b) || waited(a) - waited(b);
  }

  function renderOverview() {
    const rows = M.roles.map((role) => ({ role, d: derive(role) })).sort(attentionOrder);
    const row = ({ role, d }) => `
      <tr class="board-row" data-role="${esc(role.ref)}">
        <td><a class="role-link" href="#/role/${encodeURIComponent(role.ref)}">${esc(role.name)}</a><div class="row-sub">${esc(role.title)}</div>${bindNote(role, true)}</td>
        <td><div class="lamp-cell">${lampChip(role.lamp)}<div>${lampNote(role, d)}</div></div></td>
        <td>${d.doings.length ? d.doings.map((it) => `<div class="row-main">${esc(it.title)}</div><div class="row-sub">${esc(krLabel(it))}</div>`).join('')
            + (d.blocked && d.blocked.blocker ? `<div class="row-sub">${statusGlyph('blocked')}阻塞：${esc(waitText(d.blocked.blocker))}</div>` : '')
          : d.paused ? `<div class="row-main">${statusGlyph('paused')}已暂停 · ${esc(d.paused.title)}</div><div class="row-sub">原因：${esc(d.paused.pauseReason || '未写原因')}</div>` : ''}</td>
        <td>${d.lastDone ? `<div class="row-main">${esc(d.lastDone.title)}</div><div class="row-sub">用时 ${itemDur(d.lastDone)}</div>` : ''}</td>
        <td>${miniTrack(role, d)}</td>
      </tr>`;
    return `
      <section class="overview" aria-labelledby="board-heading">
        <h2 id="board-heading" class="sr-only" tabindex="-1">岗位现在</h2>
        <div class="board-scroll">
          <table class="board-table" aria-labelledby="board-heading">
            <colgroup><col class="col-role"><col class="col-lamp"><col><col class="col-done"><col class="col-track"></colgroup>
            <thead><tr><th><span class="sr-only">岗位</span></th><th><span class="sr-only">灯和说明</span></th><th>正在做</th><th>最近完成</th>
              <th><span class="sr-only">今日时间线</span>${trackAxis()}</th></tr></thead>
            <tbody>${rows.map(row).join('') || '<tr><td colspan="5" class="muted">还没有岗位。<a href="index.html#classes">回全部类</a>说一句话。</td></tr>'}</tbody>
          </table>
        </div>
      </section>`;
  }

  // ---------- 结构树（数据来自通用接口 GET /structure；前端不再扫店拼 O/KR） ----------
  // okr-tree 是 structure-tree 的 shape=okr 形状；kpi / todo / custom 走同一条接口。
  const STRUCT = new Map(); // key(query string) → { at, data, error, pending, maxAge, force }
  const STRUCT_RETRY_SEC = 30;
  function structureQuery(part, role, ctx) {
    part = part || {};
    ctx = ctx || {};
    const shape = part.type === 'okr-tree' ? 'okr' : String(part.shape || 'okr');
    const scope = Object.assign({ page: ctx.boardRef || '', role: (role && role.ref) || '' }, part.scope || {});
    const q = new URLSearchParams();
    q.set('shape', shape);
    ['page', 'role', 'root'].forEach((k) => { if (scope[k]) q.set(k, scope[k]); });
    q.set('summaries', '1');
    const maxAge = num(part.maxAgeSec, 60);
    q.set('maxAgeSec', String(maxAge));
    // 页面 bind.classes（role/objective/kr/item）只作用于 okr 形状；structure-tree 用 part.classes。
    const classes = part.classes || (shape === 'okr' && ctx.bindClasses && Object.keys(ctx.bindClasses).length ? ctx.bindClasses : null);
    if (classes) q.set('classes', JSON.stringify(classes));
    if (part.label) q.set('label', part.label);
    if (part.hint) q.set('hint', part.hint);
    if (part.emptyText) q.set('emptyText', part.emptyText);
    return { key: q.toString(), qs: q.toString(), shape, scope, maxAge };
  }
  function fetchStructure(sq, entry) {
    if (!API) return;
    const force = entry.force;
    entry.pending = true;
    entry.force = false;
    API.get('/structure?' + sq.qs + (force ? '&refresh=1' : '')).then((data) => {
      entry.data = data; entry.error = ''; entry.at = Date.now();
    }).catch((e) => {
      entry.error = (e && e.message) || String(e); entry.at = Date.now();
    }).then(() => { entry.pending = false; if (M && ROOT) render(false); });
  }
  function ensureStructure(sq) {
    let entry = STRUCT.get(sq.key);
    if (!entry) { entry = { at: 0, data: null, error: '', pending: false, force: false }; STRUCT.set(sq.key, entry); }
    const ttl = (entry.error ? Math.min(sq.maxAge || STRUCT_RETRY_SEC, STRUCT_RETRY_SEC) : sq.maxAge) * 1000;
    if (!entry.pending && (!entry.at || entry.force || Date.now() - entry.at >= ttl)) fetchStructure(sq, entry);
    return entry;
  }
  function invalidateStructures() { STRUCT.forEach((e) => { e.force = true; }); }

  function structureTreeHtml(entry, sq, part, opts) {
    part = part || {};
    opts = opts || {};
    const hid = opts.headingId || 'tree-heading';
    const data = entry && entry.data;
    const fallbackTitle = part.title || (sq.shape === 'okr' ? SUB_LABEL['okr-tree'] : '结构树');
    const title = (data && data.shapeLabel) || fallbackTitle;
    const hint = data && data.hint ? `<span class="muted small">${esc(data.hint)}</span>` : '';
    const head = `<div class="panel-head"><h3 id="${esc(hid)}">${esc(title)}</h3>${hint}</div>`;
    const note = (t) => `<p class="muted small" style="padding:0 20px">${t}</p>`;
    // 产品规则：没有可画的节点就不渲染这一块（加载中也不先闪空框）；接口失败仍要可见报错。
    let body;
    if (entry && entry.error && !data) {
      body = `<p class="muted small structure-error" role="alert" style="padding:0 20px">结构接口没接上（/structure）：${esc(entry.error)}。树不在页面里自己扫店补。</p>`;
    } else if (!data) {
      return '';
    } else {
      const trees = Array.isArray(data.trees) ? data.trees : [];
      const want = sq.scope && sq.scope.role;
      const nodes = [].concat(...trees.filter((t) => !want || t.role === want).map((t) => t.nodes || []));
      const tags = (s) => {
        if (!s || !s.today) return '';
        const out = [];
        if (s.doing) out.push(`<span class="tag">${statusGlyph('doing')}<b>现在在做</b></span>`);
        if (s.blocked) out.push(`<span class="tag">${statusGlyph('blocked')}<b>阻塞中</b></span>`);
        if (s.paused) out.push(`<span class="tag">${statusGlyph('paused')}<b>已暂停</b></span>`);
        out.push(`<span class="tag">今日 ${s.today} 条</span>`);
        return `<span class="tree-tags">${out.join('')}</span>`;
      };
      const descendants = (n) => (n.children || []).flatMap((c) => [c.ref].concat(descendants(c)));
      const leaf = (n) => {
        const inner = `${n.code ? `<span class="tree-kr-code">${esc(n.code)}</span> ` : ''}${esc(n.name)}${tags(n.summaries)}`;
        const kids = (n.children || []).length ? `<ul class="tree-krs">${n.children.map(leaf).join('')}</ul>` : '';
        return `<li>${n.summaries && n.summaries.hasItems
          ? `<button type="button" class="tree-kr" data-kr="${esc(n.ref)}">${inner}</button>`
          : `<div class="tree-kr">${inner}</div>`}${kids}</li>`;
      };
      if (!nodes.length) {
        if (!entry.error) return '';
        body = `<p class="muted small structure-error" role="alert" style="padding:0 20px">结构接口没接上（/structure）：${esc(entry.error)}。树不在页面里自己扫店补。</p>`;
      } else body = nodes.map((o) => {
        const code = o.code || '';
        return `
          <div class="tree-o" data-objective="${descendants(o).map(esc).join(' ')}" data-node="${esc(o.ref)}">
            <div class="tree-o-title">${esc(code)}${o.name && !code.includes('KR') ? ` ${esc(o.name)}` : ''}
              ${code.includes('KR') && o.name ? `<small>${esc(o.name)}</small>` : ''}</div>
            <ul class="tree-krs">${(o.children || []).map(leaf).join('')}</ul>
          </div>`;
      }).join('');
      if (entry.error && nodes.length) body += note(`结构刷新失败，显示的是 ${esc(data.computedAt || '上次')} 的结果：${esc(entry.error)}`);
    }
    return `
      <section class="panel structure-tree" data-shape="${esc(sq.shape)}" aria-labelledby="${esc(hid)}">
        ${head}
        ${body}
      </section>`;
  }
  function structureTree(role, part, idx) {
    const sq = structureQuery(part, role, { boardRef: M.boardRef, bindClasses: M.bindClasses });
    return structureTreeHtml(ensureStructure(sq), sq, part, { headingId: idx ? `tree-heading-${idx}` : 'tree-heading' });
  }

  function gantt(role, d) {
    const ticks = [];
    for (let m = AX0(); m <= AX1(); m += 30) ticks.push({ m, label: `${Math.floor(m / 60)}:${String(m % 60).padStart(2, '0')}` });
    const subPos = (start, end) => (pct(start) > 55 ? `right:${100 - pct(end)}%` : `left:${pct(start)}%`);
    const rows = d.items.map((it) => {
      const start = itemStart(it); const end = itemEnd(it);
      return `<div class="g-row">
          <button type="button" class="g-bar bar-${it.status}" data-item="${esc(it.ref)}" data-tip="${esc(itemTip(it))}"
            style="left:${pct(start)}%;width:${Math.max(pct(end) - pct(start), 0.6)}%" aria-label="${esc(itemTip(it).replace(/\n/g, '，'))}">
            <span class="g-label">${statusGlyph(it.status)}${esc(it.title)}</span></button>
          <div class="g-sub tnum" style="${subPos(start, end)}">${itemRange(it)} · ${itemDur(it)} · ${esc(krLabel(it))}</div>
        </div>`;
    });
    if (showIdle(role)) {
      const start = toMin(role.idleFrom);
      rows.push(`<div class="g-row"><div class="g-bar bar-idle" data-tip="${esc(idleTip(role, d))}" style="left:${pct(start)}%;width:${pct(NOW()) - pct(start)}%">
          <span class="g-label">${statusGlyph('idle')}空转：没有工作项</span></div>
          <div class="g-sub tnum" style="${subPos(start, NOW())}">${clock(role.idleFrom)}–现在 · ${duration(d.idleMinutes)} · 无挂点</div></div>`);
    }
    return `
      <section class="panel" aria-labelledby="gantt-heading">
        <div class="panel-head"><h3 id="gantt-heading">今日活动时间线</h3>
          <div class="legend"><span>${statusGlyph('done')}完成</span><span>${statusGlyph('doing')}进行中</span><span>${statusGlyph('blocked')}阻塞等待</span><span>${statusGlyph('paused')}暂停</span><span>${statusGlyph('idle')}空转</span></div></div>
        <div class="gantt-scroll" tabindex="0" role="region" aria-label="今日活动时间线，可左右滚动">
          <div class="gantt"><div class="gantt-area">
            <div class="g-axis">${ticks.map((t) => `<span class="g-tick${t.m === AX1() ? ' g-tick-end' : ''}" style="left:${pct(t.m)}%">${t.label}</span>`).join('')}
              <span class="g-now-label" style="left:${pct(NOW())}%">现在 ${clock(M.now)}</span></div>
            <div class="g-body">${ticks.map((t) => `<div class="g-grid" style="left:${pct(t.m)}%"></div>`).join('')}${rows.join('')}
              <div class="g-now" style="left:${pct(NOW())}%"></div></div>
          </div></div>
        </div>
      </section>`;
  }

  function itemsTable(role, d) {
    const rows = d.items.map((it) => `
      <tr class="item-row" data-item="${esc(it.ref)}">
        <td class="tnum">${itemRange(it)}</td>
        <td class="tnum">${itemDur(it)}</td>
        <td><div class="item-title"><button type="button" data-item="${esc(it.ref)}">${esc(it.title)}</button></div>
          <div class="muted">${esc(it.summary || '')}</div></td>
        <td><span class="result">${statusGlyph(it.status)}${statusLabel(it.status)}</span>
          ${it.result !== statusLabel(it.status) ? `<div class="result-note">${esc(it.result)}</div>` : ''}
          ${it.blocker && it.status === 'blocked' ? `<div class="resume">${hasReason(it.blocker) ? `等 ${esc(it.blocker.who || '')} · 继续条件：${esc(it.blocker.condition || '')}` : NO_REASON}</div>` : ''}
          ${it.status === 'paused' ? `<div class="resume">暂停原因：${esc(it.pauseReason || '未写原因')}</div>` : ''}</td>
        <td>${esc(krLabel(it))}</td>
      </tr>`);
    if (showIdle(role)) {
      rows.push(`<tr><td class="tnum">${clock(role.idleFrom)}–现在</td><td class="tnum">${duration(d.idleMinutes)}</td>
          <td><div class="item-title">没有工作项</div><div class="muted">没有进行中的任务，也没有报告阻塞或暂停。</div></td>
          <td><span class="result">${statusGlyph('idle')}空转</span></td><td class="muted">无挂点</td></tr>`);
    }
    return `
      <section class="panel" aria-labelledby="items-heading">
        <div class="panel-head"><h3 id="items-heading">任务明细</h3></div>
        <table class="items-table">
          <colgroup><col class="col-time"><col class="col-dur"><col><col class="col-result"><col class="col-kr"></colgroup>
          <thead><tr><th>起止</th><th>用时</th><th>任务和摘要</th><th>结果</th><th>挂的 O/KR</th></tr></thead>
          <tbody>${rows.join('') || '<tr><td colspan="5" class="muted">还没有任务。</td></tr>'}</tbody>
        </table>
      </section>`;
  }

  function renderRole(role) {
    const d = derive(role);
    const lastLog = role.lastReview;
    let callout = '';
    if (role.lamp === 'yellow' && d.blocked) {
      const b = d.blocked.blocker;
      callout = `<div class="callout is-yellow"><div class="callout-title">${hasReason(b) ? `等 ${esc(b.who || '?')} · 继续条件：${esc(b.condition)}` : `阻塞：${NO_REASON}`}</div>
        <div class="small">卡住的事：${esc(d.blocked.title)}（已等 ${itemDur(d.blocked)}）· 挂 ${esc(krLabel(d.blocked))}</div></div>`;
    } else if (d.paused) {
      callout = `<div class="callout is-paused"><div class="callout-title">已暂停：${esc(d.paused.title)}</div>
        <div class="small">原因：${esc(d.paused.pauseReason || '未写原因')}（${clock(d.paused.start) || '?'} 起，${itemDur(d.paused)}）· 挂 ${esc(krLabel(d.paused))}</div></div>`;
    } else if (role.lamp === 'red' && d.doings.length) {
      callout = `<div class="callout is-red"><div class="callout-title">窗口停住${role.lastActivityMs ? ` ${duration(d.idleMinutes)}` : ''}</div>
        <div class="small">任务仍标进行中；看板只读，不据窗口把任务改成完成。</div></div>`;
    } else if (role.lamp === 'red' && (role.lastActivityMs || role.idleFrom)) {
      const since = role.lastActivityMs
        ? new Date(role.lastActivityMs).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false, timeZone: 'America/New_York' })
        : clock(role.idleFrom);
      callout = `<div class="callout is-red"><div class="callout-title">已空转 ${duration(d.idleMinutes)}</div>
        <div class="small">${esc(since)} 后没有进行中的任务，也没有报告阻塞或暂停。</div></div>`;
    }
    const rp = rolesPart();
    const subs = (rp && rp.parts && rp.parts.length ? rp.parts : DEFAULT_PARTS[1].parts).map((p) => (typeof p === 'string' ? { type: p } : p || {}));
    let treeIdx = 0;
    const block = (p) => {
      const t = p.type;
      if (t === 'okr-tree' || t === 'structure-tree') return structureTree(role, p, treeIdx++);
      return t === 'gantt' ? gantt(role, d) : t === 'items' ? itemsTable(role, d)
        : `<section class="panel"><p class="muted" style="padding:16px 20px">未支持的块：${esc(t)}</p></section>`;
    };
    // 结构树没有节点时 block() 返回空串：不留空框，也不为空树撑两栏。
    const html = subs.map(block);
    const isTree = (p) => p.type === 'okr-tree' || p.type === 'structure-tree';
    let leftIdx = subs.findIndex(isTree);
    if (leftIdx < 0) leftIdx = 0;
    let detail;
    if (M.columns >= 2 && subs.length > 1 && html[leftIdx] && html.some((h, i) => i !== leftIdx && h)) {
      detail = `<div class="detail cols-2">${html[leftIdx]}<div class="detail-main">${html.filter((h, i) => i !== leftIdx && h).join('')}</div></div>`;
    } else {
      detail = `<div class="detail">${html.filter(Boolean).join('')}</div>`;
    }
    return `
      <section class="panel role-head is-${lampOf(role.lamp)}">
        <div class="role-head-top">
          <h2 tabindex="-1">${esc(role.name)}</h2>
          <span class="muted">${esc(role.title)}</span>
          ${lampChip(role.lamp)}
          <span class="role-review tnum">绿/红跟窗口，黄跟任务阻塞${lastLog ? `，最近复核 ${esc(clock(lastLog.at))}` : '，尚未复核'}</span>
        </div>
        ${bindNote(role, false)}
        ${callout}
        <div class="role-facts">
          <div><div class="fact-label">现在正在做</div><div class="fact-value">${d.doings.length ? LAMP.nowDoingText(d.doings.map((it) => ({ title: esc(it.title) })), role.lamp, '<br>') : d.paused ? `已暂停 · ${esc(d.paused.title)}` : LAMP.nowDoingText([], role.lamp)}</div>
            <div class="fact-sub">${d.doings.length ? d.doings.map((it) => esc(krLabel(it))).join('<br>') : d.paused ? `原因：${esc(d.paused.pauseReason || '未写原因')}` : role.lamp === 'red' ? '当前无挂点' : ''}</div></div>
          <div><div class="fact-label">最近完成</div><div class="fact-value">${d.lastDone ? esc(d.lastDone.title) : '—'}</div>
            ${d.lastDone ? `<div class="fact-sub tnum">${itemRange(d.lastDone)}，用时 ${itemDur(d.lastDone)}</div>` : ''}</div>
        </div>
        <p class="story"><span class="fact-label">今天到现在</span>${esc(storyLine(role, d))}</p>
      </section>
      ${detail}`;
  }

  function renderReview() {
    // 审查记录与最近复核时间来自 GET /reviews（只读展示写入结果）；灯来自 GET /lamps。
    const rv = M.reviews.data;
    const nameOf = new Map(M.roles.map((r) => [r.ref, r.name]));
    const log = ((rv && rv.records) || []).map((e) => Object.assign({ roleName: nameOf.get(e.role) || e.roleName || '' }, e));
    const reviewErr = M.reviews.error
      ? `<p class="muted small review-error" role="alert" style="padding:0 20px">${rv ? `审查记录刷新失败（/reviews），显示的是上次的结果：${esc(M.reviews.error)}` : `审查接口没接上（/reviews）：${esc(M.reviews.error)}。审查记录不在页面里自己扫店补。`}</p>`
      : '';
    const logRows = rv
      ? (log.map((e) => `<tr>
                  <td class="tnum">${esc(clock(e.atClock || e.at))}</td>
                  <td>${esc(e.roleName)}</td>
                  <td><span class="lamp-change">${e.from && e.from !== e.to ? `${lampChip(e.from)} → ` : ''}${lampChip(e.to)}</span></td>
                  <td>${esc(e.basis)}</td>
                </tr>`).join('') || '<tr><td colspan="4" class="muted">还没有审查记录。</td></tr>')
      : '';
    return `
      <div class="review">
        <section class="panel review-rule">
          <h2 tabindex="-1">审查台</h2>
          <ul>
            <li>灯只能由审查岗改，岗位不能给自己打灯。</li>
            <li>${esc(LAMP.LEGEND)}。黄灯必须写清等谁和继续条件。</li>
            <li>这里只展示写入结果，改灯请在 harness 里用 MCP 新增审查记录。</li>
          </ul>
        </section>
        ${!rv && !M.reviews.error ? reviewSkeleton() : `<div class="review-grid">
          <section class="panel">
            <div class="panel-head"><h3>当前的灯</h3><span class="muted small tnum">${M.lastReviewAt ? `最近复核 ${esc(clock(M.lastReviewAt))}` : ''}</span></div>
            <table class="review-table">
              <thead><tr><th>岗位</th><th>灯</th><th>依据</th></tr></thead>
              <tbody>${M.roles.map((role) => {
                const last = role.lastReview;
                return `<tr><td><a class="role-link" href="#/role/${encodeURIComponent(role.ref)}">${esc(role.name)}</a></td>
                  <td>${lampChip(role.lamp)}</td>
                  <td>${esc(last ? last.basis : rv ? '尚无记录' : '')}</td></tr>`;
              }).join('')}</tbody>
            </table>
          </section>
          <section class="panel">
            <div class="panel-head"><h3>审查记录</h3><span class="muted small">新的在上</span></div>
            ${reviewErr}
            <table class="review-table">
              <thead><tr><th>时间</th><th>岗位</th><th>变更</th><th>依据</th></tr></thead>
              <tbody>${logRows}</tbody>
            </table>
          </section>
        </div>`}
      </div>`;
  }

  // ---------- 加载骨架（接口还没回来时的空白占位，不写假岗位／假任务／假时间） ----------
  // 只在「没数据且没报错」时用；接口失败仍走可见报错，不用骨架盖住。
  // 可见区不写「加载中」；读屏靠容器 aria-busy + .sr-only 一句。
  const skBar = (w, cls = '') => `<span class="sk-bar${cls ? ` ${cls}` : ''}" style="width:${w}"></span>`;
  const skDot = () => '<span class="sk-dot"></span>';
  const skBusy = () => '<span class="sr-only">加载中</span>';
  const SK_W = ['72%', '58%', '84%', '64%', '76%', '52%', '68%'];

  function overviewSkeleton() {
    const rows = SK_W.map((w, i) => `
      <tr>
        <td>${skBar('64px', 'sk-strong')}${skBar('40px', 'sk-sub')}</td>
        <td><div class="lamp-cell">${skDot()}<div>${skBar(SK_W[(i + 3) % 7], 'sk-sub-first')}</div></div></td>
        <td>${skBar(w)}${skBar(i % 2 ? '38%' : '50%', 'sk-sub')}</td>
        <td>${skBar(SK_W[(i + 5) % 7])}${skBar('44%', 'sk-sub')}</td>
        <td><div class="sk-rail"></div></td>
      </tr>`).join('');
    return `
      <section class="overview skeleton" aria-busy="true" aria-labelledby="board-heading">
        <h2 id="board-heading" class="sr-only" tabindex="-1">岗位现在</h2>${skBusy()}
        <div class="board-scroll" aria-hidden="true">
          <table class="board-table">
            <colgroup><col class="col-role"><col class="col-lamp"><col><col class="col-done"><col class="col-track"></colgroup>
            <thead><tr><th></th><th></th><th>正在做</th><th>最近完成</th><th><div class="sk-axis">${skBar('100%', 'sk-thin')}</div></th></tr></thead>
            <tbody>${rows}</tbody>
          </table>
        </div>
      </section>`;
  }

  function roleSkeleton() {
    const head = `
      <section class="panel role-head skeleton" aria-busy="true">
        <h2 class="sr-only" tabindex="-1">岗位页</h2>${skBusy()}
        <div aria-hidden="true">
          <div class="role-head-top">${skBar('96px', 'sk-title')}${skBar('48px')}${skDot()}</div>
          <div class="role-facts">
            <div><div class="fact-label">现在正在做</div>${skBar('70%', 'sk-strong')}${skBar('46%', 'sk-sub')}</div>
            <div><div class="fact-label">最近完成</div>${skBar('62%', 'sk-strong')}${skBar('38%', 'sk-sub')}</div>
          </div>
          <div class="story">${skBar('88%')}</div>
        </div>
      </section>`;
    const gantt = `
      <section class="panel skeleton" aria-busy="true">
        <div class="panel-head"><h3>今日活动时间线</h3></div>${skBusy()}
        <div class="sk-gantt" aria-hidden="true">
          <div class="sk-g-axis">${skBar('100%', 'sk-thin')}</div>
          ${[0, 1, 2].map(() => '<div class="sk-g-row"><div class="sk-rail"></div></div>').join('')}
        </div>
      </section>`;
    const items = `
      <section class="panel skeleton" aria-busy="true">
        <div class="panel-head"><h3>任务明细</h3></div>${skBusy()}
        <table class="items-table" aria-hidden="true">
          <colgroup><col class="col-time"><col class="col-dur"><col><col class="col-result"><col class="col-kr"></colgroup>
          <thead><tr><th>起止</th><th>用时</th><th>任务和摘要</th><th>结果</th><th>挂的 O/KR</th></tr></thead>
          <tbody>${SK_W.slice(0, 4).map((w) => `<tr><td>${skBar('64px')}</td><td>${skBar('44px')}</td>
            <td>${skBar(w, 'sk-strong')}${skBar('50%', 'sk-sub')}</td><td>${skBar('56px')}</td><td>${skBar('70%')}</td></tr>`).join('')}</tbody>
        </table>
      </section>`;
    // 结构树不做骨架：产品规则是没有可画的节点就不渲染这一块（加载中也不先闪空框）。
    const rp = rolesPart();
    const subs = (rp && rp.parts && rp.parts.length ? rp.parts : DEFAULT_PARTS[1].parts).map((p) => (typeof p === 'string' ? p : (p || {}).type));
    const blocks = subs.map((t) => (t === 'gantt' ? gantt : t === 'items' ? items : '')).filter(Boolean);
    return `${head}<div class="detail">${blocks.join('')}</div>`;
  }

  function reviewSkeleton() {
    const n = Math.max(M.roles.length, 5);
    const lampRows = Array.from({ length: n }, (_, i) => `<tr><td>${skBar('56px')}</td><td>${skDot()}</td><td>${skBar(SK_W[i % 7])}</td></tr>`).join('');
    const logRows = SK_W.slice(0, 5).map((w) => `<tr><td>${skBar('40px')}</td><td>${skBar('52px')}</td>
      <td><span class="lamp-change">${skDot()}${skDot()}</span></td><td>${skBar(w)}</td></tr>`).join('');
    const card = (title, sub, head, rows) => `
          <section class="panel skeleton" aria-busy="true">
            <div class="panel-head"><h3>${title}</h3><span class="muted small">${sub}</span></div>${skBusy()}
            <table class="review-table" aria-hidden="true"><thead><tr>${head.map((h) => `<th>${h}</th>`).join('')}</tr></thead><tbody>${rows}</tbody></table>
          </section>`;
    return `<div class="review-grid">${card('当前的灯', '', ['岗位', '灯', '依据'], lampRows)}${card('审查记录', '新的在上', ['时间', '岗位', '变更', '依据'], logRows)}</div>`;
  }

  /** 没有工作条目、也没报错时，按当前（或将要进入的）视图给骨架；返回 '' 表示不用骨架。 */
  function loadingSkeleton() {
    if (M.work.data || M.work.error) return '';
    if (route.view === 'review') return '';
    const secs = sections().map((s) => s.type);
    const raw = location.hash.replace(/^#\/?/, '');
    // 岗位要等 /work-items 才知道有哪些；深链 #/role/x 或只有岗位页时先给岗位骨架。
    if (secs.includes('agent-roles') && (route.view === 'role' || raw.startsWith('role/') || !secs.includes('agent-overview'))) return roleSkeleton();
    if (route.view === 'overview') return overviewSkeleton();
    return '';
  }

  // ---------- 路由 ----------
  function parseRoute() {
    const raw = location.hash.replace(/^#\/?/, '');
    const secs = sections().map((s) => s.type);
    if (raw.startsWith('role/') && secs.includes('agent-roles')) {
      const ref = decodeURIComponent(raw.slice(5));
      const role = M.roles.find((r) => r.ref === ref);
      if (role) return { view: 'role', role };
    }
    if (raw === 'review' && secs.includes('agent-review')) return { view: 'review' };
    if (secs.includes('agent-overview')) return { view: 'overview' };
    if (secs.includes('agent-roles') && M.roles[0]) return { view: 'role', role: M.roles[0] };
    if (secs.includes('agent-review')) return { view: 'review' };
    return { view: 'empty' };
  }

  function render(moveFocus) {

    const scrollY = window.scrollY;
    route = parseRoute();
    hideTip();
    let body = '';
    const skeleton = loadingSkeleton();
    if (skeleton) body = skeleton;
    // /work-items 失败且没有上次结果：只留 apiErrorsHtml 的可见报错，不画骨架盖住它。
    else if (!M.work.data && route.view !== 'review' && (M.work.error || route.view !== 'empty')) body = '';
    else if (route.view === 'role') body = renderRole(route.role);
    else if (route.view === 'review') body = renderReview();
    else if (route.view === 'overview') body = renderOverview();
    else body = '<section class="panel"><p class="muted" style="padding:20px">这一页没有版块了。<a href="index.html#classes">回全部类</a>说一句话。</p></section>';
    ROOT.innerHTML = `<div class="agent-board">${renderChrome()}<div id="ab-view">${apiErrorsHtml()}${body}</div></div>`;
    if (route.view === 'role' && M.work.data) {
      const d = derive(route.role);
      const def = d.doings[0] || d.items[d.items.length - 1];
      if (def) selectItem(route.role, def.ref);
      placeBarLabels();
      const sc = ROOT.querySelector('.gantt-scroll');
      if (sc && !moveFocus) sc.scrollLeft = sc.scrollWidth;
    }
    if (moveFocus) {
      window.scrollTo(0, 0);
      const h = ROOT.querySelector('h2[tabindex="-1"]');
      if (h) h.focus({ preventScroll: true });
    } else {
      window.scrollTo(0, scrollY);
    }
  }

  function applyLinks(itemIds, krIds) {
    ROOT.querySelectorAll('[data-item]').forEach((el) => el.classList.toggle('is-linked', itemIds.includes(el.dataset.item)));
    ROOT.querySelectorAll('[data-kr]').forEach((el) => el.classList.toggle('is-linked', krIds.includes(el.dataset.kr)));
    ROOT.querySelectorAll('[data-objective]').forEach((el) => {
      const own = el.dataset.objective.split(' ');
      el.classList.toggle('is-linked', krIds.some((k) => own.includes(k)));
    });
  }
  function selectItem(role, ref) { const it = role.items.find((i) => i.ref === ref); if (it) applyLinks([it.ref], [it.kr]); }
  // 点结构树节点：同一条 /work-items，只换过滤条件（kr=）；结果只用来高亮，不改数据。
  let selSeq = 0;
  function selectKr(role, kr) {
    applyLinks([], [kr]);
    if (!API) return Promise.resolve();
    const seq = ++selSeq;
    return API.get(workItemsPath({ role: role.ref, kr, summaries: '0' })).then((data) => {
      if (seq !== selSeq || !ROOT) return;
      applyLinks(((data && data.items) || []).map((i) => i.ref), [kr]);
    }).catch((e) => {
      if (seq !== selSeq || !ROOT) return;
      const view = ROOT.querySelector('#ab-view');
      if (view) view.insertAdjacentHTML('afterbegin', alertBox('work-error', `按节点筛任务失败（/work-items?kr=）：${esc(errText(e))}`));
    });
  }
  function placeBarLabels() {
    ROOT.querySelectorAll('.g-bar').forEach((bar) => {
      bar.classList.remove('out-right', 'out-left');
      const label = bar.querySelector('.g-label');
      const box = bar.getBoundingClientRect();
      const w = label.getBoundingClientRect().width;
      if (w + 18 <= box.width) return;
      const area = bar.closest('.gantt-area').getBoundingClientRect();
      bar.classList.add(box.right + w + 10 <= area.right ? 'out-right' : 'out-left');
    });
  }

  // ---------- 提示 ----------
  let tooltip = null;
  function showTip(t) {
    tooltip.textContent = t.dataset.tip; tooltip.hidden = false;
    const b = t.getBoundingClientRect(); const tb = tooltip.getBoundingClientRect();
    tooltip.style.left = `${Math.min(Math.max(8, b.left), window.innerWidth - tb.width - 8)}px`;
    const above = b.top - tb.height - 8;
    tooltip.style.top = `${above >= 8 ? above : b.bottom + 8}px`;
  }
  function hideTip() { if (tooltip) tooltip.hidden = true; }

  // ---------- 交互（只读：高亮、切页、提示；写回走 harness / MCP） ----------
  function bind() {
    ROOT.addEventListener('mouseover', (e) => { const t = e.target.closest('[data-tip]'); if (t) showTip(t); else hideTip(); });
    ROOT.addEventListener('focusin', (e) => { if (e.target.matches('[data-tip]')) showTip(e.target); });
    ROOT.addEventListener('focusout', hideTip);
    ROOT.addEventListener('click', (e) => {
      if (e.target.closest('a')) return;
      if (route.view === 'overview') {
        const row = e.target.closest('.board-row');
        if (row) location.hash = `#/role/${encodeURIComponent(row.dataset.role)}`;
        return;
      }
      if (route.view !== 'role') return;
      const kr = e.target.closest('[data-kr]');
      if (kr) { selectKr(route.role, kr.dataset.kr); return; }
      const bar = e.target.closest('[data-item]');
      if (bar) selectItem(route.role, bar.dataset.item);
    });
  }

  let bound = false;
  function mount(root, page, api) {
    ROOT = root; API = api;
    tooltip = document.getElementById('tooltip');
    M = emptyModel(page);
    STRUCT.clear();
    storeSig = '';
    inflight = null; again = false;
    if (!bound) {
      bound = true;
      bind();
      window.addEventListener('hashchange', () => { if (M) render(true); });
      window.addEventListener('resize', () => { if (route && route.view === 'role') placeBarLabels(); });
    }
    render(false);
    startStatusLive();
    return refreshAll();
  }

  window.AGENT_BOARD = { mount, emptyModel, itemFromApi, assemble: () => assemble(), refreshAll: () => refreshAll(), workItemsPath: (x) => workItemsPath(x), selectKr: (r, k) => selectKr(r, k), render: (f) => render(f), renderOverview: () => renderOverview(), renderRole: (r) => renderRole(r), renderReview: () => renderReview(), renderLoading: () => loadingSkeleton(), structureQuery, structureTreeHtml, ensureStructure, invalidateStructures, _setApi: (a) => { API = a; }, _structCache: STRUCT, computeLamp, normStatus, derive: (r) => derive(r), _setModel: (m) => { M = m; }, _setRoot: (r) => { ROOT = r; }, _model: () => M, DEFAULT_PARTS, DEFAULT_CLASSES, STATUSES };
})();

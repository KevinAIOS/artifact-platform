/* 旧版只读看板（读 data.js）。已被 board.js（店内 Page brick=agent-board）取代，不再被任何页面加载。 */
/* 看板渲染：全部数据来自 data.js，没有网络请求，也没有写入入口。 */
(function () {
  'use strict';

  const B = window.BOARD;

  // ---------- 时间 ----------
  const toMin = (t) => {
    const [h, m] = t.split(':').map(Number);
    return h * 60 + m;
  };
  const clock = (t) => t.replace(/^0/, '');
  const NOW = toMin(B.now);
  const AXIS_START = toMin(B.axis.start);
  const AXIS_END = toMin(B.axis.end);
  const pct = (min) => ((min - AXIS_START) / (AXIS_END - AXIS_START)) * 100;

  function duration(minutes) {
    const h = Math.floor(minutes / 60);
    const m = minutes % 60;
    if (!h) return `${m} 分钟`;
    return m ? `${h} 小时 ${m} 分` : `${h} 小时`;
  }

  const itemStart = (it) => toMin(it.start);
  const itemEnd = (it) => (it.end ? toMin(it.end) : NOW);
  const itemDur = (it) => duration(itemEnd(it) - itemStart(it));
  const itemRange = (it) => `${clock(it.start)}–${it.end ? clock(it.end) : '现在'}`;

  // ---------- 文案和图形 ----------
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));

  const SHAPES = {
    circle: '<circle cx="8" cy="8" r="6.5" fill="currentColor"/>',
    triangle: '<path d="M8 1.2 15.4 14.6H.6Z" fill="currentColor" stroke="#6b4a00" stroke-width="1"/>',
    square: '<rect x="1.5" y="1.5" width="13" height="13" rx="1.5" fill="currentColor"/>',
    check: '<path d="M2 8.6 6.2 12.8 14 3.6" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>',
  };
  const glyph = (shape, cls) =>
    `<svg class="glyph ${cls}" viewBox="0 0 16 16" aria-hidden="true">${SHAPES[shape]}</svg>`;

  const LAMPS = {
    green: { label: '在做', shape: 'circle' },
    yellow: { label: '阻塞', shape: 'triangle' },
    red: { label: '空转', shape: 'square' },
  };
  const STATUSES = {
    done: { label: '完成', shape: 'check' },
    doing: { label: '进行中', shape: 'circle' },
    blocked: { label: '阻塞', shape: 'triangle' },
    idle: { label: '空转', shape: 'square' },
  };
  const lampGlyph = (lamp) => glyph(LAMPS[lamp].shape, `g-${lamp}`);
  const lampChip = (lamp) =>
    `<span class="lamp" role="img" aria-label="${LAMPS[lamp].label}" title="${LAMPS[lamp].label}">${lampGlyph(lamp)}</span>`;
  const statusGlyph = (s) => glyph(STATUSES[s].shape, `g-${s}`);

  // ---------- 岗位派生信息 ----------
  function findKr(role, krId) {
    for (const o of role.objectives) {
      const kr = o.krs.find((k) => k.id === krId);
      if (kr) return { o, kr };
    }
    return null;
  }

  function krLabel(role, krId) {
    const { o, kr } = findKr(role, krId);
    const objective = [o.code, o.short].filter(Boolean).join(' ');
    const result = [kr.code, kr.short || kr.title].filter(Boolean).join(' ');
    return `${objective} · ${result}`;
  }

  function derive(role) {
    const items = role.items.slice().sort((a, b) => itemStart(a) - itemStart(b));
    const doing = items.find((i) => i.status === 'doing') || null;
    const blocked = items.find((i) => i.status === 'blocked' && !i.end) || null;
    const dones = items.filter((i) => i.status === 'done');
    return {
      items,
      doing,
      blocked,
      lastDone: dones[dones.length - 1] || null,
      idleMinutes: role.idleFrom ? NOW - toMin(role.idleFrom) : 0,
    };
  }

  const mountText = (role, d) => {
    if (d.doing) return krLabel(role, d.doing.kr);
    const last = d.items[d.items.length - 1];
    return last ? `当前无挂点（上一条：${krLabel(role, last.kr)}）` : '当前无挂点';
  };

  function itemTip(role, it) {
    const lines = [
      it.title,
      `${itemRange(it)}（${itemDur(it)}）`,
      `结果：${STATUSES[it.status].label}${it.result !== STATUSES[it.status].label ? `，${it.result}` : ''}`,
      `挂：${krLabel(role, it.kr)}`,
    ];
    if (it.blocker) lines.push(`等 ${it.blocker.who} · 继续条件：${it.blocker.condition}`);
    return lines.join('\n');
  }

  const idleTip = (role, d) =>
    `${clock(role.idleFrom)}–现在（${duration(d.idleMinutes)}）\n没有工作项，也没有报告阻塞`;

  // 一句话时间线：9:00–9:27 完成… → 阻塞等待…；9:44–现在 正在…
  function storyLine(role, d) {
    let out = '';
    d.items.forEach((it, i) => {
      const prev = d.items[i - 1];
      if (it.status === 'blocked') {
        const joined = prev && prev.end === it.start;
        out += joined ? ' → ' : (out ? '；' : '');
        if (!joined) out += `${clock(it.start)} 起 `;
        const { who, condition } = it.blocker;
        out += condition.startsWith(who) ? `阻塞等待 ${condition}` : `阻塞等待 ${who}：${condition}`;
      } else {
        if (out) out += '；';
        out += `${itemRange(it)} ${it.status === 'doing' ? '正在' : ''}${it.title}`;
      }
    });
    if (role.idleFrom) out += `；${clock(role.idleFrom)}–现在 没有工作项（空转 ${duration(d.idleMinutes)}）`;
    return out;
  }

  // ---------- 顶栏和切换栏 ----------
  function renderChrome(route) {
    const counts = { green: 0, yellow: 0, red: 0 };
    B.roles.forEach((r) => { counts[r.lamp] += 1; });
    document.getElementById('counts').innerHTML = ['green', 'yellow', 'red']
      .map((l) => `<span class="count">${lampChip(l)}<b>${counts[l]}</b></span>`)
      .join('');
    document.getElementById('clock').innerHTML =
      `${esc(B.dateLabel)} <span class="tnum">${clock(B.now)}</span>`;

    const tab = (href, inner, current, cls = '') =>
      `<a class="tab ${cls}" href="${href}"${current ? ' aria-current="page"' : ''}>${inner}</a>`;
    document.getElementById('tabs').innerHTML = [
      tab('#/', '总览', route.view === 'overview'),
      ...B.roles.map((r) => tab(
        `#/role/${r.id}`,
        `${lampGlyph(r.lamp)}${esc(r.name)} <span class="muted">${esc(r.title)}</span>`,
        route.view === 'role' && route.role === r,
      )),
      tab('#/review', '审查台', route.view === 'review', 'tab-end'),
    ].join('');
  }

  // ---------- 总览 ----------
  function miniTrack(role, d) {
    const seg = (start, end, status, tip, lane) =>
      `<div class="track-seg seg-${status} lane-${lane}" data-tip="${esc(tip)}"
        style="left:${pct(start)}%;width:${Math.max(pct(end) - pct(start), 0.8)}%"></div>`;
    const segs = d.items.map((it) => seg(
      itemStart(it), itemEnd(it), it.status, itemTip(role, it),
      it.status === 'blocked' ? 'wait' : 'work',
    ));
    if (role.idleFrom) segs.push(seg(toMin(role.idleFrom), NOW, 'idle', idleTip(role, d), 'wait'));
    return `<div class="track">${segs.join('')}<div class="track-now" style="left:${pct(NOW)}%"></div></div>`;
  }

  function trackAxis() {
    const ticks = [];
    for (let m = AXIS_START; m < AXIS_END; m += 60) {
      ticks.push(`<span style="left:${pct(m)}%">${m / 60}</span>`);
    }
    return `<div class="track-axis tnum">${ticks.join('')}</div>`;
  }

  // 「等你提供手机收验证码」：看板是给管理者看的，等他的事直接称「你」，人名不写两遍
  function waitText({ who, condition }) {
    const subject = who === B.manager ? '你' : ` ${who} `;
    return condition.startsWith(who)
      ? `等${subject}${condition.slice(who.length).trim()}`
      : `等${subject.trimEnd()}：${condition}`;
  }

  // 灯后面只写灯本身说不清的事；绿灯不用解释
  function lampNote(role, d) {
    if (role.lamp === 'yellow' && d.blocked) {
      const { title, blocker } = d.blocked;
      // 继续条件已经说出卡住的事时，不再写一遍事项名
      const stuck = blocker.condition.includes(title) ? '' : `${esc(title)} · `;
      return `<div class="lamp-note">${esc(waitText(blocker))}</div>
        <div class="row-sub">${stuck}已等 ${itemDur(d.blocked)}</div>`;
    }
    if (role.lamp === 'red') return `<div class="lamp-note">${duration(d.idleMinutes)}没有工作项</div>`;
    return '';
  }

  // 排序代替分组：红灯 → 等你 → 等别人（都是等得久的在前）→ 绿灯
  function attentionOrder(a, b) {
    const rank = ({ role, d }) => {
      if (role.lamp === 'red') return 0;
      if (role.lamp !== 'yellow' || !d.blocked) return 3;
      return d.blocked.blocker.who === B.manager ? 1 : 2;
    };
    const waitedSince = ({ d }) => (d.blocked ? itemStart(d.blocked) : 0);
    return rank(a) - rank(b) || waitedSince(a) - waitedSince(b);
  }

  function boardRow({ role, d }) {
    return `
      <tr class="board-row" data-role="${role.id}">
        <td><a class="role-link" href="#/role/${role.id}">${esc(role.name)}</a><div class="row-sub">${esc(role.title)}</div></td>
        <td><div class="lamp-cell">${lampChip(role.lamp)}<div>${lampNote(role, d)}</div></div></td>
        <td>${d.doing ? `<div class="row-main">${esc(d.doing.title)}</div><div class="row-sub">${esc(krLabel(role, d.doing.kr))}</div>` : ''}</td>
        <td>${d.lastDone ? `<div class="row-main">${esc(d.lastDone.title)}</div><div class="row-sub">用时 ${itemDur(d.lastDone)}</div>` : ''}</td>
        <td>${miniTrack(role, d)}</td>
      </tr>`;
  }

  function renderOverview(view) {
    const rows = B.roles.map((role) => ({ role, d: derive(role) })).sort(attentionOrder);
    view.innerHTML = `
      <section class="overview" aria-labelledby="board-heading">
        <h2 id="board-heading" class="sr-only" tabindex="-1">七岗现在</h2>
        <div class="board-scroll">
          <table class="board-table" aria-labelledby="board-heading">
            <colgroup><col class="col-role"><col class="col-lamp"><col><col class="col-done"><col class="col-track"></colgroup>
            <thead><tr>
              <th><span class="sr-only">岗位</span></th><th><span class="sr-only">灯和说明</span></th><th>正在做</th><th>最近完成</th>
              <th><span class="sr-only">今日时间线</span>${trackAxis()}</th>
            </tr></thead>
            <tbody>${rows.map(boardRow).join('')}</tbody>
          </table>
        </div>
      </section>`;
  }

  // ---------- 岗位详情 ----------
  function okrTree(role, d) {
    const krTags = (krId) => {
      const linked = d.items.filter((i) => i.kr === krId);
      if (!linked.length) return '';
      const tags = [];
      if (linked.some((i) => i.status === 'doing')) tags.push(`<span class="tag">${statusGlyph('doing')}<b>现在在做</b></span>`);
      if (linked.some((i) => i.status === 'blocked')) tags.push(`<span class="tag">${statusGlyph('blocked')}<b>阻塞中</b></span>`);
      tags.push(`<span class="tag">今日 ${linked.length} 条</span>`);
      return `<span class="tree-tags">${tags.join('')}</span>`;
    };
    const krNode = (kr) => {
      const body = `${kr.code ? `<span class="tree-kr-code">${esc(kr.code)}</span> ` : ''}${esc(kr.title)}${krTags(kr.id)}`;
      const hasItems = d.items.some((i) => i.kr === kr.id);
      return `<li>${hasItems
        ? `<button type="button" class="tree-kr" data-kr="${kr.id}">${body}</button>`
        : `<div class="tree-kr">${body}</div>`}</li>`;
    };
    return `
      <section class="panel" aria-labelledby="tree-heading">
        <div class="panel-head"><h3 id="tree-heading">OKR 树</h3><span class="muted small">点目标看挂在上面的事</span></div>
        ${role.objectives.map((o) => `
          <div class="tree-o" data-objective="${o.krs.map((k) => k.id).join(' ')}">
            <div class="tree-o-title">${esc(o.code)}${o.title && !o.code.includes('KR') ? ` ${esc(o.title)}` : ''}
              ${o.code.includes('KR') && o.title ? `<small>${esc(o.title)}</small>` : ''}</div>
            <ul class="tree-krs">${o.krs.map(krNode).join('')}</ul>
          </div>`).join('')}
      </section>`;
  }

  function gantt(role, d) {
    const ticks = [];
    for (let m = AXIS_START; m <= AXIS_END; m += 30) {
      ticks.push({ m, label: `${Math.floor(m / 60)}:${String(m % 60).padStart(2, '0')}` });
    }
    const subPos = (start, end) => (pct(start) > 55
      ? `right:${100 - pct(end)}%`
      : `left:${pct(start)}%`);

    const rows = d.items.map((it) => {
      const start = itemStart(it);
      const end = itemEnd(it);
      return `
        <div class="g-row">
          <button type="button" class="g-bar bar-${it.status}" data-item="${it.id}" data-tip="${esc(itemTip(role, it))}"
            style="left:${pct(start)}%;width:${pct(end) - pct(start)}%"
            aria-label="${esc(itemTip(role, it).replace(/\n/g, '，'))}">
            <span class="g-label">${statusGlyph(it.status)}${esc(it.title)}</span>
          </button>
          <div class="g-sub tnum" style="${subPos(start, end)}">${itemRange(it)} · ${itemDur(it)} · ${esc(krLabel(role, it.kr))}</div>
        </div>`;
    });
    if (role.idleFrom) {
      const start = toMin(role.idleFrom);
      rows.push(`
        <div class="g-row">
          <div class="g-bar bar-idle" data-tip="${esc(idleTip(role, d))}"
            style="left:${pct(start)}%;width:${pct(NOW) - pct(start)}%">
            <span class="g-label">${statusGlyph('idle')}空转：没有工作项</span>
          </div>
          <div class="g-sub tnum" style="${subPos(start, NOW)}">${clock(role.idleFrom)}–现在 · ${duration(d.idleMinutes)} · 无挂点</div>
        </div>`);
    }

    return `
      <section class="panel" aria-labelledby="gantt-heading">
        <div class="panel-head"><h3 id="gantt-heading">今日活动时间线</h3>
          <div class="legend">
            <span>${statusGlyph('done')}完成</span>
            <span>${statusGlyph('doing')}进行中</span>
            <span>${statusGlyph('blocked')}阻塞等待</span>
            <span>${statusGlyph('idle')}空转</span>
          </div>
        </div>
        <div class="gantt-scroll" tabindex="0" role="region" aria-label="今日活动时间线，可左右滚动">
          <div class="gantt"><div class="gantt-area">
            <div class="g-axis">
              ${ticks.map((t) => `<span class="g-tick${t.m === AXIS_END ? ' g-tick-end' : ''}" style="left:${pct(t.m)}%">${t.label}</span>`).join('')}
              <span class="g-now-label" style="left:${pct(NOW)}%">现在 ${clock(B.now)}</span>
            </div>
            <div class="g-body">
              ${ticks.map((t) => `<div class="g-grid" style="left:${pct(t.m)}%"></div>`).join('')}
              ${rows.join('')}
              <div class="g-now" style="left:${pct(NOW)}%"></div>
            </div>
          </div></div>
        </div>
      </section>`;
  }

  function itemsTable(role, d) {
    const rows = d.items.map((it) => `
      <tr class="item-row" data-item="${it.id}">
        <td class="tnum">${itemRange(it)}</td>
        <td class="tnum">${itemDur(it)}</td>
        <td><div class="item-title"><button type="button" data-item-select="${it.id}">${esc(it.title)}</button></div>
          <div class="muted">${esc(it.summary)}</div></td>
        <td><span class="result">${statusGlyph(it.status)}${STATUSES[it.status].label}</span>
          ${it.result !== STATUSES[it.status].label ? `<div class="result-note">${esc(it.result)}</div>` : ''}
          ${it.blocker ? `<div class="resume">等 ${esc(it.blocker.who)} · 继续条件：${esc(it.blocker.condition)}</div>` : ''}</td>
        <td>${esc(krLabel(role, it.kr))}</td>
      </tr>`);
    if (role.idleFrom) {
      rows.push(`
        <tr>
          <td class="tnum">${clock(role.idleFrom)}–现在</td>
          <td class="tnum">${duration(d.idleMinutes)}</td>
          <td><div class="item-title">没有工作项</div><div class="muted">也没有报告阻塞。</div></td>
          <td><span class="result">${statusGlyph('idle')}空转</span></td>
          <td class="muted">无挂点</td>
        </tr>`);
    }
    return `
      <section class="panel" aria-labelledby="items-heading">
        <div class="panel-head"><h3 id="items-heading">工作项明细</h3></div>
        <table class="items-table">
          <colgroup><col class="col-time"><col class="col-dur"><col><col class="col-result"><col class="col-kr"></colgroup>
          <thead><tr><th>起止</th><th>用时</th><th>工作项和摘要</th><th>结果</th><th>挂的 O/KR</th></tr></thead>
          <tbody>${rows.join('')}</tbody>
        </table>
      </section>`;
  }

  function renderRole(view, role) {
    const d = derive(role);
    const lastLog = role.reviewLog[role.reviewLog.length - 1];
    let callout = '';
    if (role.lamp === 'yellow' && d.blocked) {
      callout = `
        <div class="callout is-yellow">
          <div class="callout-title">等 ${esc(d.blocked.blocker.who)} · 继续条件：${esc(d.blocked.blocker.condition)}</div>
          <div class="small">卡住的事：${esc(d.blocked.title)}（已等 ${itemDur(d.blocked)}）· 挂 ${esc(krLabel(role, d.blocked.kr))}</div>
        </div>`;
    } else if (role.lamp === 'red') {
      callout = `
        <div class="callout is-red">
          <div class="callout-title">已空转 ${duration(d.idleMinutes)}</div>
          <div class="small">${clock(role.idleFrom)} 后没有工作项，也没有报告阻塞。</div>
        </div>`;
    }

    view.innerHTML = `
      <section class="panel role-head is-${role.lamp}">
        <div class="role-head-top">
          <h2 tabindex="-1">${esc(role.name)}</h2>
          <span class="muted">${esc(role.title)}</span>
          ${lampChip(role.lamp)}
          <span class="role-review tnum">灯由审查岗写入，最近复核 ${clock(lastLog.at)}</span>
        </div>
        ${callout}
        <div class="role-facts">
          <div>
            <div class="fact-label">现在正在做</div>
            <div class="fact-value">${d.doing ? esc(d.doing.title) : '— 空转'}</div>
            <div class="fact-sub">${esc(mountText(role, d))}</div>
          </div>
          <div>
            <div class="fact-label">最近完成</div>
            <div class="fact-value">${d.lastDone ? esc(d.lastDone.title) : '—'}</div>
            ${d.lastDone ? `<div class="fact-sub tnum">${itemRange(d.lastDone)}，用时 ${itemDur(d.lastDone)}</div>` : ''}
          </div>
        </div>
        <p class="story"><span class="fact-label">今天到现在</span>${esc(storyLine(role, d))}</p>
      </section>
      <div class="detail">
        ${okrTree(role, d)}
        <div class="detail-main">
          ${gantt(role, d)}
          ${itemsTable(role, d)}
        </div>
      </div>`;

    // 默认高亮「现在的工作项」挂在哪；红灯岗没有当前项，就指向最后一条
    const defaultItem = d.doing || d.items[d.items.length - 1];
    if (defaultItem) selectItem(role, defaultItem.id);
    placeBarLabels();
    const scroller = view.querySelector('.gantt-scroll');
    scroller.scrollLeft = scroller.scrollWidth; // 窄屏时先露出「现在」
  }

  // ---------- 工作项和 OKR 的联动高亮 ----------
  function applyLinks(itemIds, krIds) {
    document.querySelectorAll('[data-item]').forEach((el) => {
      el.classList.toggle('is-linked', itemIds.includes(el.dataset.item));
    });
    document.querySelectorAll('[data-kr]').forEach((el) => {
      el.classList.toggle('is-linked', krIds.includes(el.dataset.kr));
    });
    document.querySelectorAll('[data-objective]').forEach((el) => {
      const own = el.dataset.objective.split(' ');
      el.classList.toggle('is-linked', krIds.some((k) => own.includes(k)));
    });
  }

  function selectItem(role, itemId) {
    const it = role.items.find((i) => i.id === itemId);
    if (it) applyLinks([it.id], [it.kr]);
  }

  function selectKr(role, krId) {
    applyLinks(role.items.filter((i) => i.kr === krId).map((i) => i.id), [krId]);
  }

  // 任务名放得下就写在条上，放不下就移到条外，不截断
  function placeBarLabels() {
    document.querySelectorAll('.g-bar').forEach((bar) => {
      bar.classList.remove('out-right', 'out-left');
      const label = bar.querySelector('.g-label');
      const barBox = bar.getBoundingClientRect();
      const labelWidth = label.getBoundingClientRect().width;
      if (labelWidth + 18 <= barBox.width) return;
      const area = bar.closest('.gantt-area').getBoundingClientRect();
      const fitsRight = barBox.right + labelWidth + 10 <= area.right;
      bar.classList.add(fitsRight ? 'out-right' : 'out-left');
    });
  }

  // ---------- 审查台 ----------
  function renderReview(view) {
    const log = B.roles
      .flatMap((role) => role.reviewLog.map((e) => ({ role, ...e })))
      .sort((a, b) => toMin(b.at) - toMin(a.at));
    const lampText = (lamp) => lampChip(lamp);

    view.innerHTML = `
      <div class="review">
        <section class="panel review-rule">
          <h2 tabindex="-1">审查台 <span class="readonly-tag">只读示意</span></h2>
          <ul>
            <li>灯只能由审查岗改，岗位不能给自己打灯。</li>
            <li>绿＝正在做；黄＝阻塞，必须写清等谁和继续条件；红＝停住或空转。</li>
            <li>这里只展示写入结果，原型没有写入入口。</li>
          </ul>
        </section>
        <div class="review-grid">
          <section class="panel">
            <div class="panel-head"><h3>当前的灯</h3><span class="muted small tnum">最近复核 ${clock(B.lastReviewAt)}</span></div>
            <table class="review-table">
              <thead><tr><th>岗位</th><th>灯</th><th>依据</th></tr></thead>
              <tbody>${B.roles.map((role) => `
                <tr>
                  <td><a class="role-link" href="#/role/${role.id}">${esc(role.name)}</a></td>
                  <td>${lampText(role.lamp)}</td>
                  <td>${esc(role.reviewLog[role.reviewLog.length - 1].basis)}</td>
                </tr>`).join('')}</tbody>
            </table>
          </section>
          <section class="panel">
            <div class="panel-head"><h3>审查记录</h3><span class="muted small">新的在上</span></div>
            <table class="review-table">
              <thead><tr><th>时间</th><th>岗位</th><th>变更</th><th>依据</th></tr></thead>
              <tbody>${log.map((e) => `
                <tr>
                  <td class="tnum">${clock(e.at)}</td>
                  <td>${esc(e.role.name)}</td>
                  <td><span class="lamp-change">${e.from && e.from !== e.to ? `${lampText(e.from)} → ` : ''}${lampText(e.to)}</span></td>
                  <td>${esc(e.basis)}</td>
                </tr>`).join('')}</tbody>
            </table>
          </section>
        </div>
      </div>`;
  }

  // ---------- 路由 ----------
  function parseRoute() {
    const parts = location.hash.replace(/^#\/?/, '').split('/');
    if (parts[0] === 'role') {
      const role = B.roles.find((r) => r.id === parts[1]);
      if (role) return { view: 'role', role };
    }
    if (parts[0] === 'review') return { view: 'review' };
    return { view: 'overview' };
  }

  let currentRoute = null;

  function render(moveFocus) {
    const route = parseRoute();
    currentRoute = route;
    hideTip();
    renderChrome(route);
    const view = document.getElementById('view');
    if (route.view === 'role') renderRole(view, route.role);
    else if (route.view === 'review') renderReview(view);
    else renderOverview(view);
    if (moveFocus) {
      window.scrollTo(0, 0);
      const heading = view.querySelector('h2[tabindex="-1"]');
      if (heading) heading.focus({ preventScroll: true });
    }
  }

  // ---------- 悬浮提示 ----------
  const tooltip = document.getElementById('tooltip');

  function showTip(target) {
    tooltip.textContent = target.dataset.tip;
    tooltip.hidden = false;
    const box = target.getBoundingClientRect();
    const tip = tooltip.getBoundingClientRect();
    const left = Math.min(Math.max(8, box.left), window.innerWidth - tip.width - 8);
    const above = box.top - tip.height - 8;
    tooltip.style.left = `${left}px`;
    tooltip.style.top = `${above >= 8 ? above : box.bottom + 8}px`;
  }

  function hideTip() {
    tooltip.hidden = true;
  }

  document.addEventListener('mouseover', (e) => {
    const target = e.target.closest('[data-tip]');
    if (target) showTip(target); else hideTip();
  });
  document.addEventListener('focusin', (e) => {
    if (e.target.matches('[data-tip]')) showTip(e.target);
  });
  document.addEventListener('focusout', hideTip);

  // ---------- 点击 ----------
  document.addEventListener('click', (e) => {
    const route = currentRoute;
    if (route.view === 'overview') {
      const row = e.target.closest('.board-row');
      if (row && !e.target.closest('a')) location.hash = `#/role/${row.dataset.role}`;
      return;
    }
    if (route.view !== 'role') return;
    const kr = e.target.closest('button[data-kr]');
    if (kr) { selectKr(route.role, kr.dataset.kr); return; }
    const bar = e.target.closest('[data-item], [data-item-select]');
    if (bar) selectItem(route.role, bar.dataset.item || bar.dataset.itemSelect);
  });

  window.addEventListener('hashchange', () => render(true));
  window.addEventListener('resize', () => {
    if (currentRoute && currentRoute.view === 'role') placeBarLabels();
  });

  render(false);
})();

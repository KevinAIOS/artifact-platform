// 「有哪些 bot」审阅面：GET /grok-bots → MCP list_bots，运行状态来自 list_status / grokbot-bridge。
(function () {
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const api = () => String(window.ARTIFACT_API || 'http://127.0.0.1:8870').replace(/\/$/, '');
  let all = [];
  let meta = null;
  let kind = 'all';

  function stateLabel(st) {
    if (st === 'working') return '工作中';
    if (st === 'needs_input') return '等你输入';
    if (st === 'idle') return '空闲';
    return '';
  }

  const LAMP = window.ARTIFACT_LAMP;

  function runCell(b) {
    if (b.kind === 'group') return '<span class="muted">—</span>';
    // 状态流不新鲜/没连上：不显示缓存里的旧状态。
    if (!LAMP.isStatusLive(meta)) return '<span class="muted">' + (meta && meta.statusKind === 'stale' ? '状态已过期' : '未连接') + '</span>';
    const st = LAMP.effectiveRunState(meta, b);
    if (!st) return '<span class="muted">未知</span>';
    const unread = b.unread ? `<span class="bots-unread">${esc(b.unread)} 未读</span>` : '';
    return `<span class="run-state rs-${esc(st)}">${esc(stateLabel(st) || st)}</span>${unread}`;
  }

  function row(b) {
    const isGroup = b.kind === 'group';
    const role = b.boundRoleRef
      ? `<span class="bots-bound">已绑 ${esc(b.boundRoleName)}</span> <span class="muted">${esc(b.boundRoleRef)}</span>`
      : `<span class="muted">${isGroup ? '群，不作岗位' : '未绑'}</span>`;
    const desc = b.description ? esc(b.description.length > 60 ? b.description.slice(0, 60) + '…' : b.description) : '';
    return `<tr class="${isGroup ? 'is-group' : ''}">
      <td><span class="bots-kind kind-${esc(b.kind)}">${isGroup ? '群' : 'bot'}</span></td>
      <td>${esc(b.name)}${b.title ? ` <span class="muted">${esc(b.title)}</span>` : ''}</td>
      <td>${role}</td>
      <td>${runCell(b)}</td>
      <td>${esc(b.harness)}</td>
      <td class="bots-id">${esc(b.id)}</td>
      <td class="bots-desc" title="${esc(b.description)}">${desc}</td>
    </tr>`;
  }

  function render() {
    const sum = document.getElementById('bots-summary');
    const table = document.getElementById('bots-table');
    if (!meta || !meta.ok) {
      table.hidden = true;
      sum.className = 'bots-error';
      sum.textContent = 'MCP 没拿到清单：' + ((meta && meta.error) || '未知错误');
      return;
    }
    const rows = kind === 'all' ? all : all.filter((b) => b.kind === kind);
    const nBot = all.filter((b) => b.kind === 'bot').length;
    const nGroup = all.filter((b) => b.kind === 'group').length;
    const nBound = all.filter((b) => b.boundRoleRef).length;
    const dangling = (meta.danglingBindings || []).map((d) => d.boundRoleName).filter(Boolean);
    sum.className = '';
    sum.textContent = `共 ${all.length} 条：bot ${nBot}、群 ${nGroup}；已绑岗位 ${nBound}。`
      + (meta.live ? ` 来源：${meta.source}（实时身份）` : ` 来源：${meta.source}（资料副本，不是实时身份）`)
      + (dangling.length ? ` 注意：岗位 ${dangling.join('、')} 绑的 bot 不在清单里。` : '');
    table.querySelector('tbody').innerHTML = rows.map(row).join('');
    table.hidden = false;
  }

  function load() {
    return fetch(api() + '/grok-bots')
      .then((res) => res.json())
      .then((data) => { meta = data; all = (data && data.bots) || []; render(); })
      .catch((e) => { meta = { ok: false, statusConnected: false, statusKind: 'unreachable', error: '对照 API 不可达（' + e.message + '）' }; render(); });
  }

  function startLive() {
    const url = api() + '/grok-status/stream';
    // 轮询兜底：监视进程挂了时文件不再变，SSE 不会推；靠轮询才能看到「已过期」。
    setInterval(load, 10000);
    try {
      const es = new EventSource(url);
      es.onmessage = () => { load(); };
      es.onerror = () => {};
    } catch (e) {}
  }

  document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('.bots-filter button').forEach((btn) => {
      btn.addEventListener('click', () => {
        kind = btn.dataset.kind;
        document.querySelectorAll('.bots-filter button').forEach((b) => b.setAttribute('aria-pressed', String(b === btn)));
        render();
      });
    });
    load().then(startLive);
  });
})();

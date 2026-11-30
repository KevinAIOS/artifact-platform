// 纯前端示意：说话框只在本标签页生成草拟任务，不发送到任何地方。
(function () {
  const { classes, signals, tasks, signalStates } = window.DATA;
  const STORE = "artifact-ui-prototype-v2";
  const store = Object.assign({ signalStates: {}, drafts: [] },
    JSON.parse(sessionStorage.getItem(STORE) || "{}"));
  const save = () => sessionStorage.setItem(STORE, JSON.stringify(store));

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const status = (label, kind) =>
    `<span class="status"><i class="dot ${kind}"></i>${esc(label)}</span>`;
  const taskKind = (s) => (s === "进行中" ? "live" : s === "草拟中" ? "draft" : "idle");
  const isActive = (t) => t.status === "进行中" || t.status === "草拟中";
  const MUTED_DASH = '<span class="muted">—</span>';

  // 用户注册的类没有实例和指标，入口直接进台账。
  const classHref = (c) => (c.registered ? `overview-ledger.html?id=${c.id}` : `overview.html?id=${c.id}`);
  const signalHref = (s) => `signal.html?id=${s.id}`;
  const taskHref = (t) => (t.signalId ? `signal.html?id=${t.signalId}#t-${t.id}` : null);

  const classById = (id) => classes.find((c) => c.id === id);
  const allTasks = () => store.drafts.concat(tasks);
  const classTasks = (c) => allTasks().filter((t) => t.classIds.includes(c.id));
  const signalTasks = (s) => allTasks().filter((t) => t.signalId === s.id);
  const classSignals = (c) => bySeverity(signals.filter((s) => s.classIds.includes(c.id)));
  const signalClasses = (s) => s.classIds.map(classById).filter(Boolean);

  /* ---------- 指标 ---------- */
  const fmt = (m, v) => (v == null ? "—" : `${m.prefix || ""}${v}${m.suffix || ""}`);

  // 加权指标 = Σ(值 × 权重) / Σ权重，不是各实例的平均。
  function aggregate(list, m) {
    if (m.agg === "ok") return list.filter((a) => a.kind === "ok").length;
    const valued = list.filter((a) => a[m.key] != null);
    if (m.agg === "sum") return valued.reduce((n, a) => n + a[m.key], 0);
    const weight = valued.reduce((n, a) => n + a[m.weight], 0);
    return weight ? Math.round(valued.reduce((n, a) => n + a[m.key] * a[m.weight], 0) / weight) : null;
  }

  const signalInstances = (s) => signalClasses(s).flatMap((c) => c.instances);

  // 把信号里的指标配置和类上的同名指标定义合并，并算出当前读数。
  function signalReads(s) {
    const owners = signalClasses(s);
    return s.metrics.map((sm) => {
      const owner = owners.find((c) => c.metrics.some((m) => m.key === sm.key));
      const m = Object.assign({}, owner && owner.metrics.find((x) => x.key === sm.key), sm);
      return Object.assign(m, { current: aggregate(signalInstances(s), m) });
    });
  }
  const readLine = (s) => signalReads(s).map((m) => `${fmt(m, m.current)} ${m.label}`).join(" · ") || "暂无读数";

  /* ---------- 信号状态 ---------- */
  const stateOf = (s) => signalStates.find((x) => x.key === (store.signalStates[s.id] || s.state));
  const severity = (s) => signalStates.indexOf(stateOf(s));
  function bySeverity(list) {
    return list.slice().sort((a, b) => severity(a) - severity(b));
  }

  function bindTalk(scope, onDraft) {
    const form = $("talk");
    const input = form.querySelector("input");
    const button = form.querySelector("button");
    input.placeholder = `${scope.prompt}，例如：${scope.hint}`;
    input.setAttribute("aria-label", scope.prompt);
    input.addEventListener("input", () => { button.disabled = !input.value.trim(); });
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const text = input.value.trim();
      if (!text) return;
      store.drafts.unshift({
        id: "d" + Date.now(), name: text, role: `待${scope.owner}分派`,
        classIds: scope.classIds, signalId: scope.signalId,
        objects: null, objectsNote: "待确定", review: "待定",
        before: scope.before(), after: "—", status: "草拟中", children: [],
      });
      save();
      input.value = "";
      button.disabled = true;
      $("talk-note").textContent = "已生成一条草拟任务（示意，未发送到任何地方）";
      onDraft();
    });
  }


  
/* ---------- Artifact 列表（平台 store / API） ---------- */
  function kindLabel(k) {
    if (k === "virtual" || k === "虚") return "虚";
    if (k === "real" || k === "实") return "实";
    return k ? esc(k) : '<span class="muted">—</span>';
  }

  function sortedArtifacts(list) {
    const rows = (list || window.DATA.platformArtifacts || []).slice();
    // store appends newest last → reverse for「最新」
    return rows.reverse();
  }

  function renderArtifactRows(list, opts) {
    opts = opts || {};
    const all = sortedArtifacts(list);
    const limit = opts.limit != null ? opts.limit : null;
    const shown = limit != null ? all.slice(0, limit) : all;
    const count = $("artifact-count");
    if (count) {
      count.textContent = limit != null && all.length > limit
        ? `最新 ${shown.length} / 共 ${all.length} 个`
        : `${all.length} 个`;
    }
    const tbody = $("artifact-rows");
    if (!tbody) return;
    const emptyMsg = opts.emptyMsg
      || (limit != null
        ? '还没有 Artifact。在下方描述一下即可。'
        : '还没有 Artifact。');
    tbody.innerHTML = shown.map((a) => {
      const classes = (a.classes || []).map(esc).join("、") || '<span class="muted">—</span>';
      const signals = (a.signals || []).map(esc).join("、") || '<span class="muted">—</span>';
      return `<tr id="a-${esc(a.id)}"><td class="row-name">${esc(a.name)}</td>
        <td class="muted small" style="max-width:240px;word-break:break-all">${esc(a.reference || "")}</td>
        <td>${classes}</td><td>${signals}</td><td>${kindLabel(a.kind)}</td></tr>`;
    }).join("") || `<tr><td colspan="5" class="muted empty">${emptyMsg}</td></tr>`;
  }

  function refreshHomeArtifacts(list) {
    const page = document.body.dataset.page;
    if (page === "artifacts-all") renderArtifactRows(list, { limit: null });
    else renderArtifactRows(list, { limit: 5 });
  }

  function API_SHORT() {
    try {
      return (window.REGISTRY && window.REGISTRY.apiBase) || "8770";
    } catch (e) { return "8770"; }
  }


  function presentHarnesses() {
    const data = window.DATA.harnesses;
    const list = (data && data.harnesses) || [];
    return list.filter((h) => h && h.present);
  }

  // Known names, only so a typed @Name parses before/without a scan. Whether a
  // harness can actually be sent to is decided by the server scan (dispatchable).
  const KNOWN_HARNESSES = [
    { id: "claude", name: "Claude" },
    { id: "codex", name: "Codex" },
    { id: "cursor", name: "Cursor" },
    { id: "opencode", name: "OpenCode" },
    { id: "grok-bot-box", name: "Grok Bot", aliases: ["grok", "grokbot", "grok-bot"] },
  ];

  /* @ menu: scanned harnesses the server marks dispatchable, in scan order.
     Before a scan arrives, list the known names (the server still refuses
     non-dispatchable ones with a clear error). */
  function mentionableHarnesses() {
    const data = window.DATA.harnesses;
    const list = ((data && data.harnesses) || []).filter((h) => h && h.id);
    if (!list.length) return KNOWN_HARNESSES.map((h) => Object.assign({}, h));
    return list
      .filter((h) => h.dispatchable)
      .map((h) => Object.assign({}, h, { name: h.name || String(h.id) }));
  }

  /* Every known/scanned name parses as an @, dispatchable or not, so the
     server can return a clear error instead of a silent default. */
  function parseableHarnesses() {
    const data = window.DATA.harnesses;
    const list = ((data && data.harnesses) || []).filter((h) => h && h.id);
    const byId = new Map();
    const known = new Map(KNOWN_HARNESSES.map((h) => [h.id, h]));
    list.forEach((h) => {
      const k = known.get(String(h.id)) || {};
      byId.set(String(h.id), Object.assign({}, h, { name: h.name || k.name || String(h.id), aliases: k.aliases }));
    });
    KNOWN_HARNESSES.forEach((h) => { if (!byId.has(h.id)) byId.set(h.id, Object.assign({}, h)); });
    return [...byId.values()];
  }

  /* lowercased id / one-word aliases → harness (names are matched separately). */
  function harnessIdMap(present) {
    const byId = new Map();
    present.forEach((h) => {
      byId.set(String(h.id).toLowerCase(), h);
      (h.aliases || []).forEach((a) => { if (!byId.has(a)) byId.set(String(a).toLowerCase(), h); });
    });
    return byId;
  }

  /* Server-chosen no-@ default (first dispatchable on this host), or null. */
  function defaultHarnessName() {
    const data = window.DATA.harnesses;
    if (!data || !data.defaultHarness) return null;
    if (data.defaultHarnessName) return String(data.defaultHarnessName);
    const hit = ((data.harnesses) || []).find((h) => h && h.id === data.defaultHarness);
    return (hit && hit.name) || String(data.defaultHarness);
  }

  function parseHarnessMentions(raw) {
    const text0 = String(raw || "");
    const present = parseableHarnesses();
    const byName = new Map(present.map((h) => [String(h.name).toLowerCase(), h]));
    const byId = harnessIdMap(present);
    const found = [];
    const re = /@([A-Za-z0-9][\w.-]*)/g;
    let m;
    while ((m = re.exec(text0))) {
      const key = m[1].toLowerCase();
      const hit = byName.get(key) || byId.get(key);
      if (hit && !found.some((x) => x.id === hit.id)) found.push(hit);
    }
    const cleaned = text0.replace(/@([A-Za-z0-9][\w.-]*)/g, (full, name) => {
      const key = String(name).toLowerCase();
      return (byName.has(key) || byId.has(key)) ? " " : full;
    }).replace(/\s+/g, " ").trim();
    return { harnesses: found, cleaned, raw: text0 };
  }

  /* First completed @harness in the string (exact name or id). Later @ are plain. */
  function firstHarnessMention(raw) {
    const text0 = String(raw || "");
    const present = parseableHarnesses();
    const byName = new Map(present.map((h) => [String(h.name).toLowerCase(), h]));
    const byId = harnessIdMap(present);
    const re = /@([A-Za-z0-9][\w.-]*)/g;
    let m;
    while ((m = re.exec(text0))) {
      const key = m[1].toLowerCase();
      const hit = byName.get(key) || byId.get(key);
      if (!hit) continue;
      const token = m[1].toLowerCase();
      if (token !== String(hit.name).toLowerCase() && !byId.has(token)) continue;
      return { start: m.index, end: m.index + m[0].length, hit: hit, text: m[0] };
    }
    return null;
  }

  function renderUtterHighlight() {
    const input = $("utter-input");
    const hl = $("utter-highlight");
    if (!input) return;
    const field = input.closest(".utter-field");
    const val = input.value;
    if (field) field.classList.toggle("has-text", !!val);
    if (!hl) return;
    const first = val ? firstHarnessMention(val) : null;
    if (!val) {
      hl.textContent = "";
    } else if (!first) {
      hl.textContent = val;
    } else {
      hl.innerHTML = esc(val.slice(0, first.start))
        + '<span class="mention-primary">' + esc(val.slice(first.start, first.end)) + "</span>"
        + esc(val.slice(first.end));
    }
    hl.scrollLeft = input.scrollLeft;
  }

  let __mentionOpen = false;
  let __mentionIgnoreDoc = 0;
  let __mentionSig = "";

  function mentionMenuEl() {
    return $("mention-menu");
  }

  function positionMentionMenu() {
    const menu = mentionMenuEl();
    const input = $("utter-input");
    const field = input && input.closest(".utter-field");
    if (!menu || !input || !field) return;
    const rect = field.getBoundingClientRect();
    const gap = 6;
    const width = Math.max(rect.width, 220);
    let left = rect.left;
    if (left + width > window.innerWidth - 8) left = Math.max(8, window.innerWidth - width - 8);
    menu.style.position = "fixed";
    menu.style.left = left + "px";
    menu.style.width = width + "px";
    menu.style.right = "auto";
    menu.style.bottom = "auto";
    menu.style.top = (rect.bottom + gap) + "px";
    menu.style.zIndex = "9999";
  }

  function hideMentionMenu() {
    const menu = mentionMenuEl();
    const input = $("utter-input");
    __mentionOpen = false;
    __mentionSig = "";
    if (menu) {
      menu.hidden = true;
      menu.innerHTML = "";
      menu.dataset.active = "";
    }
    if (input) input.setAttribute("aria-expanded", "false");
  }

  function insertMention(h) {
    const input = $("utter-input");
    if (!input || !h) return;
    __mentionIgnoreDoc = Date.now() + 400;
    const val = input.value;
    const pos = input.selectionStart != null ? input.selectionStart : val.length;
    const before = val.slice(0, pos);
    const after = val.slice(pos);
    const at = before.lastIndexOf("@");
    if (at < 0) return;
    const next = before.slice(0, at) + "@" + h.name + " " + after;
    input.value = next;
    const caret = at + ("@" + h.name + " ").length;
    hideMentionMenu();
    input.focus();
    input.setSelectionRange(caret, caret);
    const submit = $("utter-submit");
    if (submit) submit.disabled = !input.value.trim();
    renderUtterHighlight();
  }

  function showMentionMenu(query) {
    const menu = mentionMenuEl();
    const input = $("utter-input");
    if (!menu || !input) return;
    const q = String(query || "").toLowerCase();
    let items = mentionableHarnesses();
    if (q) {
      items = items.filter((h) =>
        String(h.name).toLowerCase().includes(q) ||
        String(h.id).toLowerCase().includes(q));
    }
    if (!items.length) {
      hideMentionMenu();
      return;
    }
    const sig = items.map((h) => h.id).join("|") + "#" + q;
    if (__mentionOpen && __mentionSig === sig) {
      positionMentionMenu();
      return;
    }
    __mentionSig = sig;
    __mentionOpen = true;
    menu.innerHTML = items.map((h, i) =>
      `<div class="mention-item" role="option" tabindex="-1" data-id="${esc(h.id)}" data-idx="${i}" aria-selected="false">
        <span class="mention-name">@${esc(h.name)}</span>
      </div>`).join("");
    menu.hidden = false;
    // 默认不 sticky 高亮第一项；只有键盘上下才设 active
    menu.dataset.active = "-1";
    input.setAttribute("aria-expanded", "true");
    menu.querySelectorAll(".mention-item").forEach((el) => {
      el.addEventListener("mouseenter", () => {
        menu.dataset.active = "-1";
        menu.querySelectorAll(".mention-item").forEach((x) => x.setAttribute("aria-selected", "false"));
      });
    });
    positionMentionMenu();
  }

  function mentionQueryAtCaret(input) {
    const val = input.value;
    const pos = input.selectionStart != null ? input.selectionStart : val.length;
    const before = val.slice(0, pos);
    const at = before.lastIndexOf("@");
    if (at < 0) return null;
    if (at > 0 && /[\w]/.test(before[at - 1])) return null;
    const frag = before.slice(at + 1);
    if (/[\s]/.test(frag)) return null;
    const first = firstHarnessMention(val);
    // Menu only for the first @. A later @ (after a completed first mention) is plain text.
    if (first && first.end <= at) return null;
    return frag;
  }

  function moveMentionActive(delta) {
    const menu = mentionMenuEl();
    if (!menu || menu.hidden) return;
    const items = [...menu.querySelectorAll(".mention-item")];
    if (!items.length) return;
    let idx = Number(menu.dataset.active);
    if (Number.isNaN(idx)) idx = -1;
    if (idx < 0) idx = delta > 0 ? 0 : items.length - 1;
    else idx = (idx + delta + items.length) % items.length;
    menu.dataset.active = String(idx);
    items.forEach((el, i) => el.setAttribute("aria-selected", i === idx ? "true" : "false"));
    const active = items[idx];
    if (active && active.scrollIntoView) active.scrollIntoView({ block: "nearest" });
  }

  function acceptMentionActive() {
    const menu = mentionMenuEl();
    if (!menu || menu.hidden) return false;
    const idx = Number(menu.dataset.active);
    if (Number.isNaN(idx) || idx < 0) return false;
    const el = menu.querySelector(`.mention-item[data-idx="${idx}"]`);
    if (!el) return false;
    const hit = parseableHarnesses().find((x) => x.id === el.dataset.id)
      || mentionableHarnesses().find((x) => x.id === el.dataset.id);
    if (!hit) return false;
    insertMention(hit);
    return true;
  }

  function bindHarnessSilent() {
    if (window.__harnessSilentBound) return;
    window.__harnessSilentBound = true;
    const tick = () => {
      if (!window.REGISTRY || !window.REGISTRY.refreshHarnesses) return;
      window.REGISTRY.refreshHarnesses(false).then(syncInstallTip).catch(() => {});
    };
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) tick();
    });
    if (!window.__harnessTimer) {
      window.__harnessTimer = setInterval(tick, 10 * 1000);
    }
  }

  /* ---------- 一句话找／建（已不再作为面板顶部提交路径；提交走 /harnesses/dispatch） ---------- */
  function parseUtterance(raw) {
    const text = String(raw || "").trim();
    if (!text) return null;
    let name = text;
    let className = "";
    let kind = "";

    // 类=xxx / 类：xxx / 挂上Xxx类 / 类是Xxx
    let m = text.match(/(?:类\s*[=＝:：]\s*|挂上|挂到|挂给)\s*[《「]?([^》」\s，,。；;]+?)[》」]?(?:类)?(?:\s|$|[，,。；;])/);
    if (m) className = m[1].replace(/类$/, "").trim();
    if (!className) {
      m = text.match(/类\s*(?:是|为)\s*[《「]?([^》」\s，,。；;]+)/);
      if (m) className = m[1].replace(/类$/, "").trim();
    }

    // 《name》 or 「name」
    m = text.match(/[《「]([^》」]+)[》」]/);
    if (m) name = m[1].trim();
    else {
      // 把X建成… / 建一个叫X的… / 找X
      m = text.match(/(?:把|将)\s*(.+?)\s*(?:建成|创建成|做成|建成虚|建成实)/);
      if (m) name = m[1].replace(/[《」「》]/g, "").trim();
      else {
        m = text.match(/(?:建一个|新建|创建)\s*(?:叫|名为)?\s*[《「]?([^》」，,。；;]+)/);
        if (m) name = m[1].trim();
        else {
          m = text.match(/(?:去找|找一下|查找|搜索)\s*[《「]?([^》」，,。；;]+)/);
          if (m) name = m[1].trim();
        }
      }
    }

    // strip trailing class phrases from name
    name = name
      .replace(/[，,].*$/, "")
      .replace(/(?:，|,)?\s*(?:挂上|挂到|类\s*[=＝:：]).*$/, "")
      .replace(/\s*(?:建成|创建成|做成).*$/, "")
      .replace(/^(?:这篇|这个|那个)/, "")
      .trim();

    if (/虚/.test(text)) kind = "virtual";
    else if (/实/.test(text) && !/实现|实际|实验/.test(text)) kind = "real";

    if (!name) name = text.slice(0, 40);
    return { name, className: className || undefined, kind: kind || undefined, raw: text };
  }

  function flashArtifactRow(id) {
    if (!id) return;
    const row = document.getElementById("a-" + id);
    if (!row) return;
    row.classList.add("row-flash");
    row.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  function setUtterNote(msg, kind) {
    const note = $("utter-note");
    if (!note) return;
    note.textContent = msg || "";
    note.dataset.kind = kind || "";
  }

  // Same sentence as api/harness_dispatch.py NO_DISPATCHABLE_MESSAGE (the scan's
  // defaultReason wins when present). Shown in the note line as soon as the scan
  // says nothing is dispatchable; sending still goes to the server (honest 400).
  const NO_DISPATCHABLE_MESSAGE = "这台跑面板接口的机器上还没有可派发的助手。请先在这台机器上安装 harness，再发送。没有改发给别的助手。";
  let shownInstallTip = "";

  function syncInstallTip() {
    const note = $("utter-note");
    const data = window.DATA.harnesses;
    if (!note || !data) return;
    const tip = data.defaultHarness ? "" : String(data.defaultReason || NO_DISPATCHABLE_MESSAGE);
    // 锁定那句下面：服务端给的安装步骤（装在跑面板接口的机器上）；有可派发助手时收起。
    if (window.COMPOSE_HELP) {
      window.COMPOSE_HELP.paint($("utter-steps"), tip ? window.COMPOSE_HELP.installStepsHtml(data, window.ARTIFACT_API) : "");
    }
    const showingTip = !!shownInstallTip && note.textContent === shownInstallTip;
    if (tip && (!note.textContent || showingTip)) {
      setUtterNote(tip, "");
      shownInstallTip = tip;
    } else if (!tip && showingTip) {
      setUtterNote("", "");
      shownInstallTip = "";
    }
  }

  function bindUtterPanel() {
    const form = $("utter-form");
    const input = $("utter-input");
    const submit = $("utter-submit");
    const menu = mentionMenuEl();
    if (!form || !input || !submit || !menu) return;

    const syncMention = () => {
      submit.disabled = !input.value.trim();
      renderUtterHighlight();
      const q = mentionQueryAtCaret(input);
      if (q != null) showMentionMenu(q);
      else hideMentionMenu();
    };

    input.addEventListener("input", syncMention);
    input.addEventListener("scroll", () => { renderUtterHighlight(); });
    input.addEventListener("keyup", (e) => {
      if (["ArrowDown", "ArrowUp", "Enter", "Escape", "Tab"].includes(e.key)) return;
      syncMention();
    });
    input.addEventListener("click", syncMention);
    window.addEventListener("resize", () => { if (__mentionOpen) positionMentionMenu(); });
    window.addEventListener("scroll", () => { if (__mentionOpen) positionMentionMenu(); }, true);

    input.addEventListener("keydown", (e) => {
      const open = __mentionOpen && menu && !menu.hidden;
      if (open && e.key === "ArrowDown") {
        e.preventDefault();
        moveMentionActive(1);
        return;
      }
      if (open && e.key === "ArrowUp") {
        e.preventDefault();
        moveMentionActive(-1);
        return;
      }
      if (open && (e.key === "Enter" || e.key === "Tab")) {
        if (acceptMentionActive()) {
          e.preventDefault();
          return;
        }
      }
      if (open && e.key === "Escape") {
        e.preventDefault();
        hideMentionMenu();
        return;
      }
    });

    // 用 pointerdown 选中，避免 click 被销毁节点 / blur 抢走
    menu.addEventListener("pointerdown", (e) => {
      const item = e.target.closest(".mention-item");
      if (!item) return;
      e.preventDefault();
      e.stopPropagation();
      const hit = parseableHarnesses().find((x) => x.id === item.dataset.id)
        || mentionableHarnesses().find((x) => x.id === item.dataset.id);
      if (hit) insertMention(hit);
    });

    document.addEventListener("pointerdown", (e) => {
      if (!__mentionOpen) return;
      if (Date.now() < __mentionIgnoreDoc) return;
      if (e.target.closest("#mention-menu")) return;
      if (e.target.closest(".utter-field")) return;
      hideMentionMenu();
    }, true);

    syncInstallTip();
    if (window.REGISTRY && window.REGISTRY._harnessesReady) {
      Promise.resolve(window.REGISTRY._harnessesReady).then(syncInstallTip).catch(() => {});
    }

    const SOFT_TIMEOUT_MS = 6 * 60 * 1000;
    const POLL_MS = 2000;

    function remountAfterJob() {
      // 业务页（page.html）等监听这个事件自己重画；首页继续走下面的重挂
      try { window.dispatchEvent(new CustomEvent("artifact:store-changed")); } catch (e) {}
      if (document.body.dataset.page === "page") return Promise.resolve();
      const arts = window.REGISTRY.refreshArtifacts
        ? window.REGISTRY.refreshArtifacts().then((list) => {
            refreshHomeArtifacts(list);
            return list;
          })
        : Promise.resolve();
      const views = window.VIEWS && window.VIEWS.mountViews
        ? window.VIEWS.mountViews("views-root")
        : (window.REGISTRY.refreshViews ? window.REGISTRY.refreshViews() : Promise.resolve());
      return Promise.all([Promise.resolve(arts), Promise.resolve(views)]).catch(() => {});
    }

    function harnessLabel(harness, fallback) {
      const name = (harness && (harness.name || harness.id)) || fallback || "harness";
      return name;
    }

    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const raw = input.value.trim();
      if (!raw) return;
      if (!window.REGISTRY || !window.REGISTRY.dispatchHarness) {
        setUtterNote("平台接口还没接上派发。", "err");
        return;
      }
      // Only parse @harness mentions to pick harnessId. Do not use
      // parseUtterance or createViewFromUtterance as the decision path.
      const mentioned = parseHarnessMentions(raw);
      const targetHarness = mentioned.harnesses[0] || null;
      const harnessId = targetHarness ? targetHarness.id : undefined;
      submit.disabled = true;
      hideMentionMenu();
      // 不 @ 时服务端选本机第一个能派发的助手；扫描已给出名字就用它。
      const pendingName = harnessLabel(targetHarness, defaultHarnessName() || "本机第一个能派发的助手");
      setUtterNote("已交给 " + pendingName + " 处理…", "pending");

      // 业务页的输入框：带上这页的 ref（页不在店里时由助手按这句话决定建不建）。
      const pageCtx = document.body.dataset.page === "page" && window.PAGE && window.PAGE.dispatchContext
        ? window.PAGE.dispatchContext() : null;
      window.REGISTRY.dispatchHarness(raw, harnessId, pageCtx).then((res) => {
        const jobId = res && res.jobId;
        const harness = (res && res.harness) || targetHarness || { name: pendingName };
        const label = harnessLabel(harness, pendingName);
        if (!jobId) {
          submit.disabled = !input.value.trim();
          setUtterNote("派发没有返回任务编号。", "err");
          return;
        }
        input.value = "";
        submit.disabled = true;
        hideMentionMenu();
        renderUtterHighlight();
        setUtterNote("已交给 " + label + " 处理…", "pending");
        const t0 = Date.now();
        let softShown = false;

        function applyJob(job) {
          const status = job && job.status;
          if (status === "done") {
            remountAfterJob();
            const msg = (job && job.message) ? String(job.message).trim() : "";
            setUtterNote(msg || ("已交给 " + label + " 处理完成。"), "ok");
            submit.disabled = !input.value.trim();
            return true;
          }
          if (status === "error") {
            remountAfterJob();
            const err = (job && (job.error || job.message)) ? String(job.error || job.message) : "任务失败";
            setUtterNote(err, "err");
            submit.disabled = !input.value.trim();
            return true;
          }
          if (!softShown && Date.now() - t0 >= SOFT_TIMEOUT_MS) {
            softShown = true;
            const alive = job && job.alive;
            setUtterNote(
              "已交给 " + label + " 处理较久（超过约 6 分钟）" +
              (alive === false ? "，进程状态不明，仍在等待结果。" : "，任务仍在跑。"),
              "pending"
            );
          }
          return false;
        }

        function poll() {
          window.REGISTRY.getHarnessJob(jobId).then((job) => {
            if (applyJob(job)) return;
            setTimeout(poll, POLL_MS);
          }).catch((err) => {
            setUtterNote("查询任务失败：" + (err && err.message ? err.message : String(err)), "err");
            submit.disabled = !input.value.trim();
          });
        }
        setTimeout(poll, POLL_MS);
      }).catch((err) => {
        submit.disabled = !input.value.trim();
        setUtterNote((err && err.message) ? err.message : String(err), "err");
      });
    });
  }

  /* ---------- 入口页 ---------- */
  function classCard(c) {
    const ok = aggregate(c.instances, { agg: "ok" });
    const sigs = classSignals(c);
    const flagged = sigs.filter((s) => stateOf(s).key !== "normal");
    const health = flagged.length
      ? status(`${flagged.length} 个需关注`, stateOf(flagged[0]).kind)
      : status("全部正常", "ok");
    return `<div class="ledger-entry-wrap" id="c-${c.id}"><a class="entry" href="${classHref(c)}">
      <div class="entry-kind">${c.instances.length} 个${esc(c.noun)} · ${ok} 个可用</div>
      <div class="entry-name">${esc(c.name)}</div>
      <p class="entry-text">${esc(c.desc)}</p>
      <div class="entry-foot">
        <span>${sigs.length} 个信号</span>${health}
        <span class="entry-tasks">${classTasks(c).filter(isActive).length} 个进行中任务</span>
      </div>
    </a><a class="ledger-entry-link" href="overview-ledger.html?id=${c.id}">实例台账 ›</a></div>`;
  }

  function renderSignalRows() {
    const classId = $("filter-class").value;
    const stateKey = $("filter-state").value;
    const list = bySeverity(signals).filter((s) =>
      (!classId || s.classIds.includes(classId)) && (!stateKey || stateOf(s).key === stateKey));
    if ($("signal-count")) $("signal-count").textContent = "";
    $("signal-rows").innerHTML = list.map((s) => {
      const st = stateOf(s);
      const links = signalClasses(s).map((c) => `<a href="${classHref(c)}">${esc(c.name)}</a>`).join("<br>");
      return `<tr id="s-${s.id}"><td><a class="row-name" href="${signalHref(s)}">${esc(s.name)}</a></td>
        <td>${links}</td><td>${status(st.label, st.kind)}</td>
        <td class="muted small">${esc(readLine(s))}</td>
        <td class="num">${signalTasks(s).filter(isActive).length}</td></tr>`;
    }).join("") || '<tr><td colspan="5" class="muted empty">没有符合条件的信号</td></tr>';
  }

  function renderIndex() {
    const arts = window.DATA.platformArtifacts || [];
    refreshHomeArtifacts(arts);
    const cc = $("class-count");
    if (cc) cc.textContent = `${classes.length} 个`;
    const cards = $("class-cards");
    if (cards) cards.innerHTML = classes.map(classCard).join("");
    const fc = $("filter-class");
    const fs = $("filter-state");
    if (fc && fs) {
      fc.innerHTML = '<option value="">全部类</option>' +
        classes.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("");
      fs.innerHTML = '<option value="">全部状态</option>' +
        signalStates.map((s) => `<option value="${s.key}">${esc(s.label)}</option>`).join("");
      fc.addEventListener("change", renderSignalRows);
      fs.addEventListener("change", renderSignalRows);
      renderSignalRows();
    }
  }

  /* ---------- 类总览页 ---------- */
  function renderOverview(c) {
    const list = c.instances;
    const ok = aggregate(list, { agg: "ok" });
    const active = classTasks(c).filter(isActive);
    const sumMetric = c.metrics.find((m) => m.agg === "sum");

    $("strip-count").textContent = `进行中任务 ${active.length}`;
    $("strip").innerHTML = active.map((t) => {
      const body = `<span class="chip-name"><i class="dot ${taskKind(t.status)}"></i>${esc(t.name)}</span>
        <span class="chip-meta">${esc(t.role)} · 复盘 ${esc(t.review)}</span>`;
      const href = taskHref(t);
      return href ? `<a class="chip" href="${href}">${body}</a>` : `<div class="chip">${body}</div>`;
    }).join("");

    $("stats").innerHTML = [[`目标${c.noun}`, list.length], [`可用${c.noun}`, ok],
      ["待处理", list.length - ok],
      ...(sumMetric ? [[sumMetric.label, fmt(sumMetric, aggregate(list, sumMetric))]] : []),
      ["进行中任务", active.length]]
      .map(([k, v]) => `<div class="stat"><div class="stat-label">${esc(k)}</div><div class="stat-value">${esc(v)}</div></div>`)
      .join("");

    const sigs = classSignals(c);
    $("signal-count").textContent = `挂在这类上的信号 ${sigs.length}`;
    $("signal-links").innerHTML = sigs.map((s) => {
      const st = stateOf(s);
      return `<a class="signal-link" href="${signalHref(s)}">
        <span class="link-name">${esc(s.name)}</span>${status(st.label, st.kind)}
        <span class="link-read">${esc(readLine(s))}</span><span class="arrow">›</span></a>`;
    }).join("");

    $("instances-title").textContent = `${c.noun}实例`;
    $("window-note").textContent = c.windowNote;
    $("thead").innerHTML = `<tr><th>对象</th><th>状态</th>${c.metrics.map((m) =>
      `<th class="num">${esc(m.label)}</th>`).join("")}<th>进行中任务</th></tr>`;

    $("rows").innerHTML = list.map((a) => {
      const t = tasks.find((x) => x.id === a.task);
      const href = t && taskHref(t);
      const cell = !t ? MUTED_DASH : href ? `<a href="${href}">${esc(t.name)}</a>` : esc(t.name);
      return `<tr id="a-${a.id}"><td>${esc(a.name)}</td><td>${status(a.state, a.kind)}</td>
        ${c.metrics.map((m) => `<td class="num">${a[m.key] == null ? MUTED_DASH : esc(fmt(m, a[m.key]))}</td>`).join("")}
        <td>${cell}</td></tr>`;
    }).join("");

    const assigned = new Set(list.map((a) => a.task).filter(Boolean)).size;
    $("totals").innerHTML = `<tr><td>汇总</td><td>${ok} / ${list.length} 可用</td>
      ${c.metrics.map((m) => `<td class="num">${esc(fmt(m, aggregate(list, m)))}</td>`).join("")}
      <td>${assigned} 个任务</td></tr>`;
  }

  /* ---------- 信号页 ---------- */
  function renderSignalState(sig) {
    const s = stateOf(sig);
    $("signal-status").innerHTML = status(s.label, s.kind);
    $("mode-title").textContent = s.mode;
    $("mode-text").textContent = s.text.replace("{owner}", sig.owner);
    $("mode").dataset.kind = s.kind;
  }

  const expanded = new Set();

  function taskRow(t, child) {
    const hasKids = t.children && t.children.length > 0;
    const open = expanded.has(t.id);
    const toggle = hasKids
      ? `<button class="caret" data-id="${t.id}" aria-expanded="${open}" aria-label="${open ? "收起" : "展开"}子任务">${open ? "▾" : "▸"}</button>`
      : '<span class="caret-space"></span>';
    const name = child ? esc(t.name) : t.link ? `<a href="${t.link}">${esc(t.name)}</a>` : esc(t.name);
    const count = hasKids ? `<span class="kids">${t.children.length} 个子任务</span>` : "";
    return `<tr id="t-${t.id}" class="${child ? "child" : ""}">
      <td><div class="task-name">${child ? "" : toggle}<span>${name}${count}</span></div></td>
      <td>${esc(t.role)}</td>
      <td>${t.objects != null && /\+/.test(t.objectsNote) ? `<span class="obj-n">${t.objects}</span> ` : ""}<span class="${t.objects == null || /\+/.test(t.objectsNote) ? "muted small" : ""}">${esc(t.objectsNote)}</span></td>
      <td class="num">${esc(t.review)}</td>
      <td class="num">${esc(t.before)}</td>
      <td class="num ${/\d/.test(t.after) ? "" : "muted"}">${esc(t.after)}</td>
      <td>${status(t.status, taskKind(t.status))}</td></tr>`;
  }

  function renderTasks(sig) {
    const top = signalTasks(sig);
    const kids = top.flatMap((t) => t.children);
    const withKids = top.filter((t) => t.children.length);
    $("task-summary").textContent = `${top.length} 个顶层任务 · ${kids.length} 个子任务`;
    $("task-rows").innerHTML = top.map((t) =>
      taskRow(t, false) + (expanded.has(t.id) ? t.children.map((c) => taskRow(c, true)).join("") : "")
    ).join("") || '<tr><td colspan="7" class="muted empty">这个信号目前没有带动任务</td></tr>';
    $("show-all").disabled = withKids.length === 0;
    $("show-all").checked = withKids.length > 0 && withKids.every((t) => expanded.has(t.id));
  }

  function renderSignal(sig) {
    const reads = signalReads(sig);
    const classLinks = signalClasses(sig);

    $("crumb").innerHTML = `<a href="index.html#artifacts">Artifact</a> › ${classLinks
      .map((c) => `<a href="${classHref(c)}">${esc(c.name)}</a>`).join(" + ")}`;
    $("signal-name").textContent = sig.name;
    $("cfg-level").textContent = sig.level;
    $("cfg-window").textContent = sig.window;
    $("cfg-metrics").textContent = reads.map((m) => m.label).join(" / ") || sig.note || "未配置";
    $("cfg-objects").innerHTML = classLinks.map((c) =>
      `<div><a href="${classHref(c)}">${esc(c.name)} · ${c.instances.length} 个${esc(c.noun)}</a></div>`).join("");
    $("reads").innerHTML = reads.map((m) => `
      <div class="stat"><div class="stat-label">${esc(m.label)}</div><div class="stat-value">${esc(fmt(m, m.current))}</div><div class="stat-note">预期 ${m.op === ">=" ? "≥" : "≤"} ${esc(fmt(m, m.value))}</div></div>`).join("")
      || '<p class="muted small">还没有配置可计算的指标，暂无读数。</p>';
    $("read-format").textContent = reads.length
      ? `读数格式：${reads.map((m) => m.label).join(" / ")}，按任务涉及对象统计。`
      : "配置指标后，这里会说明读数格式。";

    const current = stateOf(sig).key;
    $("states").innerHTML = signalStates.slice().reverse().map((s) => `<label class="radio">
      <input type="radio" name="state" value="${s.key}" ${s.key === current ? "checked" : ""}><span>${esc(s.label)}</span></label>`).join("");
    $("states").addEventListener("change", (e) => {
      store.signalStates[sig.id] = e.target.value;
      save();
      renderSignalState(sig);
    });

    $("task-rows").addEventListener("click", (e) => {
      const b = e.target.closest(".caret");
      if (!b) return;
      expanded.has(b.dataset.id) ? expanded.delete(b.dataset.id) : expanded.add(b.dataset.id);
      renderTasks(sig);
    });
    $("show-all").addEventListener("change", (e) => {
      signalTasks(sig).filter((t) => t.children.length).forEach((t) =>
        e.target.checked ? expanded.add(t.id) : expanded.delete(t.id));
      renderTasks(sig);
    });

    const related = bySeverity(signals.filter((s) =>
      s.id !== sig.id && s.classIds.some((id) => sig.classIds.includes(id))));
    $("siblings").innerHTML = related.length ? `<div class="strip-label">同类的其他信号 ${related.length}</div>
      <div class="strip">${related.map((s) => {
        const st = stateOf(s);
        return `<a class="chip" href="${signalHref(s)}"><span class="chip-name"><i class="dot ${st.kind}"></i>${esc(s.name)}</span>
          <span class="chip-meta">${esc(st.label)}</span></a>`;
      }).join("")}</div>` : "";

    renderSignalState(sig);
    renderTasks(sig);
  }

  /* ---------- 注册页：写入 sessionStorage 后跳回首页，用 #锚点 高亮新项 ---------- */
  function bindRegisterForm(submit) {
    const form = $("register-form");
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const data = new FormData(form);
      const error = submit((key) => data.get(key).trim(), data);
      $("form-error").textContent = error || "";
    });
  }

  function renderRegisterClass() {
    bindRegisterForm((text) => {
      const [name, desc, noun] = ["name", "desc", "noun"].map(text);
      if (!name || !desc || !noun) return "名称、说明、实例单位都要填写";
      location.href = `index.html?focus=c-${REGISTRY.addClass({ name, desc, noun })}#artifacts`;
    });
  }

  function renderRegisterSignal() {
    $("class-options").innerHTML = classes.map((c) => `<label>
      <input type="checkbox" name="classIds" value="${c.id}"><span>${esc(c.name)}</span></label>`).join("");
    $("state-options").innerHTML = signalStates.map((s) =>
      `<option value="${s.key}" ${s.key === "normal" ? "selected" : ""}>${esc(s.label)}</option>`).join("");
    bindRegisterForm((text, data) => {
      const name = text("name");
      const note = text("note");
      const classIds = data.getAll("classIds");
      if (!name || !note) return "名称和观测说明都要填写";
      if (!classIds.length) return "至少选择 1 个类";
      location.href = `index.html?focus=s-${REGISTRY.addSignal({ name, classIds, note, state: text("state") })}#artifacts`;
    });
  }


  function renderRegisterArtifact() {
    const dl = $("class-name-options");
    if (dl) {
      const names = new Set(classes.map((c) => c.name));
      (window.DATA.platformArtifacts || []).forEach((a) => (a.classes || []).forEach((n) => names.add(n)));
      window.REGISTRY.listClassesFromApi().then((apiNames) => {
        apiNames.forEach((n) => names.add(n));
        dl.innerHTML = [...names].map((n) => `<option value="${esc(n)}">`).join("");
      }).catch(() => {
        dl.innerHTML = [...names].map((n) => `<option value="${esc(n)}">`).join("");
      });
    }
    bindRegisterForm((text) => {
      const name = text("name");
      const reference = text("reference");
      const kind = text("kind");
      const className = text("className");
      if (!name) return "名称必填";
      const btn = $("register-form").querySelector("button");
      btn.disabled = true;
      window.REGISTRY.upsertArtifact({
        name, reference: reference || undefined, kind: kind || undefined,
        className: className || undefined,
      }).then((art) => {
        const id = art && art.id ? encodeURIComponent(art.id) : "";
        location.href = `index.html?created=${id}#artifacts`;
      }).catch((err) => {
        btn.disabled = false;
        $("form-error").textContent = String(err.message || err);
      });
      return "创建中…";
    });
  }

  /* ---------- 路由：详情页靠 ?id= 决定渲染哪个类／信号，缺失或无效就回到入口列表 ---------- */
  const page = document.body.dataset.page;
  const id = new URLSearchParams(location.search).get("id");

  if (page === "page") {
    // 业务页宿主：内容由 page.js 渲染，这里只接顶部一句话 → harness
    bindUtterPanel();
    bindHarnessSilent();
  } else if (page === "index") {
    renderIndex();
    bindUtterPanel();
    bindHarnessSilent();
    function mountDynamicViews() {
      if (window.VIEWS && window.VIEWS.mountViews) {
        window.VIEWS.mountViews("views-root").catch(function () {});
      }
    }
    mountDynamicViews();
    if (window.REGISTRY && window.REGISTRY._ready) {
      window.REGISTRY._ready.then(mountDynamicViews).catch(function () {});
    }
    window.addEventListener("load", mountDynamicViews);
    const params = new URLSearchParams(location.search);
    const created = params.get("created");
    const focus = params.get("focus"); // c-xxx / s-xxx / a-xxx
    const focusHome = () => {
      const hash = (location.hash || "").replace(/^#/, "");
      // 无 hash 或明确 artifacts → 回到 Artifact 卡；#classes/#signals 深链保留
      if (!hash || hash === "artifacts" || created || (focus && focus.startsWith("a-"))) {
        const sec = $("artifacts");
        if (sec) sec.scrollIntoView({ behavior: "smooth", block: "start" });
      }
      if (created) {
        const row = document.getElementById("a-" + created);
        if (row) {
          row.classList.add("row-flash");
          row.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      }
      if (focus) {
        const el = document.getElementById(focus) || document.getElementById(focus.replace(/^a-/, "a-"));
        if (el) {
          el.classList.add("row-flash");
          // 仍先停在 Artifact 卡；用户点「全部类」再看。新注册类/信号只闪一下不抢走主界面。
        }
      }
    };
    setTimeout(focusHome, 50);
    // 顶栏点品牌 / Artifact 时 hash 变化也滚回
    function syncTopTabs() {
      const hash = (location.hash || "").replace(/^#/, "");
      const tabs = document.querySelectorAll(".topbar .tabs a");
      tabs.forEach((a) => {
        const toClasses = (a.getAttribute("href") || "").includes("classes");
        if (toClasses && (hash === "classes" || hash === "signals" || hash.startsWith("c-") || hash.startsWith("s-"))) {
          a.setAttribute("aria-current", "page");
        } else if (toClasses) {
          a.removeAttribute("aria-current");
        }
      });
    }
    syncTopTabs();
    window.addEventListener("hashchange", () => {
      const hash = (location.hash || "").replace(/^#/, "");
      if (hash === "artifacts" || hash === "") {
        const sec = $("artifacts");
        if (sec) sec.scrollIntoView({ behavior: "smooth", block: "start" });
      }
      syncTopTabs();
    });
    if (window.REGISTRY && window.REGISTRY._ready) {
      window.REGISTRY._ready.then(() => refreshHomeArtifacts()).catch(() => {});
    }
  } else if (page === "artifacts-all") {
    refreshHomeArtifacts();
    if (window.REGISTRY && window.REGISTRY._ready) {
      window.REGISTRY._ready.then(() => refreshHomeArtifacts()).catch(() => {});
    }
  } else if (page === "register-artifact") {
    renderRegisterArtifact();
  } else if (page === "register-class") {
    renderRegisterClass();
  } else if (page === "register-signal") {
    renderRegisterSignal();
  } else if (page === "overview") {
    const c = classById(id);
    if (!c) { location.replace("index.html#artifacts"); return; }
    document.title = `${c.name} · 类总览`;
    $("class-name").textContent = c.name;
    renderOverview(c);
    bindTalk({
      prompt: "对着这类说话", hint: c.talkHint, owner: c.owner,
      classIds: [c.id], signalId: null, before: () => "—",
    }, () => renderOverview(c));
  } else if (page === "overview-ledger") {
    const c = classById(id);
    if (!c) { location.replace("index.html#artifacts"); return; }
    document.title = `${c.name} · 实例台账`;
    renderOverviewLedger(c);
  } else {
    const sig = signals.find((s) => s.id === id);
    if (!sig) { location.replace("index.html#artifacts"); return; }
    document.title = `${sig.name} · 信号`;
    renderSignal(sig);
    bindTalk({
      prompt: "对着这个信号说话", hint: sig.talkHint, owner: sig.owner,
      classIds: sig.classIds, signalId: sig.id,
      before: () => signalReads(sig).map((m) => fmt(m, m.current)).join(" / ") || "—",
    }, () => renderTasks(sig));
  }

  /* ---------- 实例台账页：类 = 一张实例表；信号只留一条旁路链接 ---------- */
  function renderOverviewLedger(c) {
    const list = c.instances;
    const metrics = c.metrics.slice(-2);
    const activeTask = (a) => {
      const t = tasks.find((x) => x.id === a.task);
      return t && isActive(t) ? t : null;
    };
    const views = [
      { key: "all", label: "全部", match: () => true },
      { key: "abnormal", label: "异常或非正常", match: (a) => a.kind !== "ok" },
      { key: "tasks", label: "进行中有任务", match: (a) => activeTask(a) },
    ];
    let view = views[0];

    function paintViews() {
      $("ledger-views").innerHTML = views.map((v) =>
        `<button type="button" data-view="${v.key}" aria-pressed="${v === view}">${esc(v.label)} ${list.filter(v.match).length}</button>`).join("");
    }

    function paintRows() {
      $("rows").innerHTML = list.filter(view.match).map((a) => {
        const t = activeTask(a);
        const href = t && taskHref(t);
        const name = !t ? "" : href ? `<a href="${href}">${esc(t.name)}</a>` : esc(t.name);
        return `<tr id="a-${a.id}"><td class="row-name">${esc(a.name)}</td><td>${status(a.state, a.kind)}</td>
          <td>${esc(a.owner)}</td><td class="muted small">${esc(a.updated)}</td>
          ${metrics.map((m) => `<td class="num">${a[m.key] == null ? MUTED_DASH : esc(fmt(m, a[m.key]))}</td>`).join("")}
          <td>${t ? 1 : '<span class="muted">0</span>'}<span class="ledger-task-name">${name}</span></td></tr>`;
      }).join("") || `<tr><td colspan="${5 + metrics.length}" class="muted empty">这个视图下没有实例</td></tr>`;
    }

    function paintSummary() {
      const states = new Map();
      list.forEach((a) => {
        const s = states.get(a.state) || { kind: a.kind, n: 0 };
        s.n += 1;
        states.set(a.state, s);
      });
      $("ledger-summary").innerHTML = [...states].map(([label, s]) =>
        `<span>${status(label, s.kind)} <b>${s.n}</b></span>`).join("") +
        `<span class="ledger-summary-tasks">进行中任务 <b>${classTasks(c).filter(isActive).length}</b></span>`;

      const drafts = classTasks(c).filter((t) => t.status === "草拟中");
      $("ledger-drafts").innerHTML = drafts.length
        ? `本类草拟任务 ${drafts.length}（尚未关联到具体实例）${drafts.map((t) =>
            `<div>${status(t.name, "draft")}</div>`).join("")}`
        : "";
    }

    $("class-name").textContent = c.name;
    $("instance-count").textContent = `${list.length} 个${c.noun}`;
    $("old-overview").href = classHref(c);
    $("window-note").textContent = c.windowNote;
    $("thead").innerHTML = `<tr><th>${esc(c.noun)}</th><th>状态</th><th>负责人 / Agent</th><th>最近更新</th>${metrics.map((m) =>
      `<th class="num">${esc(m.label)}</th>`).join("")}<th>进行中任务</th></tr>`;

    const sigs = classSignals(c);
    $("ledger-signals").innerHTML = `<span class="ledger-signals-label">本类相关信号 ${sigs.length}</span>` +
      sigs.map((s) => {
        const st = stateOf(s);
        return `<a href="${signalHref(s)}" title="${esc(st.label)}"><i class="dot ${st.kind}"></i>${esc(s.name)}</a>`;
      }).join("");

    $("ledger-views").addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      view = views.find((v) => v.key === b.dataset.view);
      paintViews();
      paintRows();
    });

    paintViews();
    paintRows();
    paintSummary();
    bindTalk({
      prompt: "对着这类说话", hint: c.talkHint, owner: c.owner,
      classIds: [c.id], signalId: null, before: () => "—",
    }, paintSummary);
  }
})();

// 「全部类」的一句话输入框（空态和日常共用一份，classes-live.js 调用）。
// 2026-11-24（t451u／t452u）：输入框挂在「全部类」标题下、内容上面的 #catalog-compose，店里有没有内容都在。
//   - 空态：店是空的（0 个真实类且 0 个对象），或地址带 ?empty=1 预览：背后是一块「做好以后的看板」示例截图，
//     输入框浮在上面（body.catalog-empty 的样式），占位是锁定的浅色虚字。
//   - 日常：店里有内容：没有示例底图、没有 body.catalog-empty，同一个输入框作为普通输入区留在标题下面。
//   同一个 DOM 节点跨两种模式保留，所以「已交给 … 处理…」、完成／失败说明在空态→有内容之后仍在真看板上。
//   任务结束（以及运行中每 10 秒）发 artifact:store-changed：目录（classes-live.js）和顶栏（nav.js）都会自己重读。
// 发送走 /harnesses/dispatch：不 @ 时不传 harnessId，由服务端交给「这台机器上
// 第一个真正能派发的助手」（按扫描清单的固定顺序；自动带平台 MCP 和 skill）。
// @ 列表来自 GET /harnesses 的扫描结果里 dispatchable 的助手；@ 了已知但不能派发的名字，
// 照样发给服务端，由服务端如实报错，不会改发给别的助手。
// 扫描说一个都不能派发（defaultHarness 为空）时，输入框下的说明行直接写安装提示，
// 和服务端 400 的句子相同（NO_DISPATCHABLE_MESSAGE）；照样可以发送，由服务端如实报错。
// 没有可派发的助手时，说明行下面列出服务端给的安装步骤（compose-help.js）；日常模式下窗口状态上报缺失／停了，
// 且店里有用窗口灯的看板时，同一位置给恢复命令。不出横幅，不自动 grokbot launch。
// ?empty=1 预览不派发，避免写进已有数据的店。
// 时机：示例底图只在该面真正没有内容时出现（或 ?empty=1 强制预览）；有了内容就只显示真实看板 + 日常输入框。
(function () {
  "use strict";
  var V = "202611240600";
  // 浅色虚字占位（只在空态／?empty=1 预览出现；店里有内容时整块空态都不渲染）。
  var PLACEHOLDER = "@你有的harness，想把哪些进展放到这块看板上";
  var DIALOG_LABEL = "一句话交给本机 harness 搭看板";
  // 日常（店里有内容）：普通输入区的占位，不写死默认助手名。
  var DAILY_PLACEHOLDER = "说一句话，交给扫描到的第一个可派发助手（@ 可换）";
  var DAILY_LABEL = "一句话交给面板这台机器上的助手";
  // 扫描结果里的默认助手名（服务端 defaultHarness）；没扫到时为空，文案说「第一个能派发的助手」。
  var defaultName = "";
  var GENERIC_DEFAULT = "本机第一个能派发的助手";
  // 与 api/harness_dispatch.py NO_DISPATCHABLE_MESSAGE 同一句（服务端扫描的 defaultReason 优先）。
  var NO_DISPATCHABLE_MESSAGE = "这台跑面板接口的机器上还没有可派发的助手。请先在这台机器上安装 harness，再发送。没有改发给别的助手。";
  // 扫描返回且没有可派发的助手时，为安装提示文本；否则为空。
  var installTip = "";
  var scanData = null;
  var reporterHelp = "";
  var onScan = null;
  // 已知名字（只用来识别 @，不代表能派发；能否派发以服务端为准）。
  var KNOWN = [
    { id: "claude", name: "Claude" },
    { id: "codex", name: "Codex" },
    { id: "cursor", name: "Cursor" },
    { id: "opencode", name: "OpenCode" },
    { id: "grok-bot-box", name: "Grok Bot", aliases: ["grok", "grokbot", "grok-bot"] }
  ];
  // @ 菜单：扫描返回后只放 dispatchable 的；扫描没回来前先列已知名字（服务端仍会把关）。
  var MENU = KNOWN.slice();
  var HARNESSES = KNOWN.slice(); // 用来识别 @ 的全集
  var SAMPLE_SRC = "screenshots/journey-proto-sample-board-202611200732.png";
  var previewMode = false;
  var mode = null;      // "empty" | "preview" | "daily"
  var mounted = false;  // 输入框只挂一次，跨模式保留

  function apiBase() {
    return String(window.ARTIFACT_API || "").replace(/\/$/, "");
  }

  function api(path, opts) {
    return fetch(apiBase() + path, Object.assign({
      headers: { "Content-Type": "application/json" }
    }, opts || {})).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) {
        if (!res.ok || (data && data.ok === false)) {
          throw new Error((data && data.error) || ("HTTP " + res.status));
        }
        return data;
      });
    });
  }

  // 按扫描（服务端顺序）重建：识别全集 = 已知 ∪ 扫描；菜单 = 扫描里 dispatchable 的。
  function mergeHarnesses(data) {
    var list = (data && data.harnesses) || [];
    var known = {};
    KNOWN.forEach(function (h) { known[h.id] = h; });
    var all = [], seen = {}, menu = [];
    list.forEach(function (h) {
      if (!h || !h.id || seen[h.id]) return;
      seen[h.id] = true;
      var k = known[h.id] || {};
      var item = { id: h.id, name: h.name || k.name || h.id, aliases: k.aliases, dispatchable: !!h.dispatchable };
      all.push(item);
      if (item.dispatchable) menu.push(item);
    });
    KNOWN.forEach(function (h) { if (!seen[h.id]) all.push(h); });
    HARNESSES = all;
    scanData = data || null;
    if (list.length) MENU = menu;
    defaultName = "";
    installTip = (data && !data.defaultHarness) ? (data.defaultReason || NO_DISPATCHABLE_MESSAGE) : "";
    if (data && data.defaultHarness) {
      var d = all.filter(function (h) { return h.id === data.defaultHarness; })[0];
      defaultName = (data.defaultHarnessName) || (d && d.name) || String(data.defaultHarness);
    }
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function isPreview() {
    try { return new URLSearchParams(location.search).get("empty") === "1"; } catch (e) { return false; }
  }

  /* ---------- 主体 ---------- */
  // 空态底图（只在空态／?empty=1 预览渲染进 #catalog-root）。
  function stageHtml() {
    return '<div class="ce-stage" aria-hidden="true">' +
        '<div class="ce-sample">' +
          '<img class="ce-shot" alt="" src="' + SAMPLE_SRC + "?v=" + V + '">' +
        "</div>" +
        '<div class="ce-veil"></div>' +
      "</div>";
  }

  function placeholderFor(m) { return m === "daily" ? DAILY_PLACEHOLDER : PLACEHOLDER; }
  function labelFor(m) { return m === "daily" ? DAILY_LABEL : DIALOG_LABEL; }

  // 输入框（挂在 #catalog-compose，空态和日常共用）。空态时 body.catalog-empty 的样式让它浮在底图上。
  function composeHtml(m) {
    var ph = placeholderFor(m);
    return '<section class="ce-dialog catalog-compose artifact-home-card" id="catalog-compose-card" aria-label="' + labelFor(m) + '">' +
        '<form class="talk utter-talk" id="utter-form" autocomplete="off">' +
          '<div class="utter-field">' +
            '<div id="utter-highlight" class="utter-highlight" aria-hidden="true"></div>' +
            '<input id="utter-input" name="utter" autocomplete="off" maxlength="200" placeholder="' + ph +
              '" aria-label="' + ph + '" aria-autocomplete="list" aria-controls="mention-menu" aria-expanded="false">' +
          "</div>" +
          '<button type="submit" id="utter-submit" disabled>发送</button>' +
        "</form>" +
        '<p class="talk-note" id="utter-note" role="status"></p>' +
        '<div class="talk-steps" id="utter-steps" hidden></div>' +
      "</section>";
  }

  function ensureMenu() {
    if (document.getElementById("mention-menu")) return;
    var menu = document.createElement("div");
    menu.id = "mention-menu"; menu.className = "mention-menu";
    menu.setAttribute("role", "listbox"); menu.hidden = true;
    menu.dataset.owner = "catalog-compose";
    document.body.appendChild(menu);
  }

  // 说明行下面的步骤：没有可派发助手 → 安装步骤；日常模式 → 窗口状态上报的恢复步骤（只在缺失／停了时）。
  function paintSteps() {
    var H = window.COMPOSE_HELP;
    var el = document.getElementById("utter-steps");
    if (!H || !el) return;
    var html = installTip ? H.installStepsHtml(scanData, apiBase()) : (mode === "daily" ? reporterHelp : "");
    H.paint(el, html);
  }

  function refreshReporterHelp() {
    var H = window.COMPOSE_HELP;
    if (!H || !H.fetchReporterHtml || mode !== "daily") return;
    H.fetchReporterHtml(apiBase()).then(function (html) {
      reporterHelp = mode === "daily" ? (html || "") : "";
      paintSteps();
    });
  }

  function applyMode(m) {
    var changed = mode !== m;
    mode = m;
    previewMode = m === "preview";
    var card = document.getElementById("catalog-compose-card");
    var input = document.getElementById("utter-input");
    if (changed && input) {
      input.setAttribute("placeholder", placeholderFor(m));
      input.setAttribute("aria-label", placeholderFor(m));
    }
    if (changed && card) card.setAttribute("aria-label", labelFor(m));
    var host = document.getElementById("catalog-compose");
    if (host) { host.hidden = false; host.dataset.mode = m; }
    if (m !== "daily") reporterHelp = "";
    paintSteps();
    if (m === "daily") refreshReporterHelp();
  }

  // 挂（或复用）输入框。返回是否挂上（老缓存的 index.html 没有 #catalog-compose 时补一个）。
  function mount(m) {
    var host = document.getElementById("catalog-compose");
    if (!host) {
      var root = document.getElementById("catalog-root");
      if (!root || !root.parentNode || !root.parentNode.insertBefore) return false;
      host = document.createElement("div");
      host.id = "catalog-compose";
      root.parentNode.insertBefore(host, root);
    }
    if (!mounted || !document.getElementById("utter-form")) {
      mode = null;
      host.innerHTML = composeHtml(m);
      ensureMenu();
      wireTalk();
      mounted = true;
      applyMode(m);
      if (apiBase()) {
        api("/harnesses").then(function (data) {
          mergeHarnesses(data);
          if (onScan) onScan();
        }).catch(function () {});
      }
      return true;
    }
    applyMode(m);
    return true;
  }

  // 有内容时由 classes-live.js 调用：撤掉空态的 body 标记和预览状态（示例底图随 #catalog-root 重画消失）。
  // 输入框本身不撤：日常模式留在标题下面。
  function clear() {
    previewMode = false;
    document.body.classList.remove("catalog-empty");
    if (document.body.dataset) delete document.body.dataset.catalogMode;
  }

  // 店里有内容：普通输入区（没有底图、没有 catalog-empty）。
  function daily() {
    clear();
    return mount("daily");
  }

  function render(opts) {
    opts = opts || {};
    document.body.classList.add("catalog-empty");
    document.body.dataset.catalogMode = opts.preview ? "empty-preview" : "empty";
    var sub = document.getElementById("catalog-sub");
    if (sub) sub.textContent = "";
    var root = document.getElementById("catalog-root");
    root.removeAttribute("aria-busy");
    root.innerHTML = stageHtml();
    mount(opts.preview ? "preview" : "empty");
  }

  // 通知页面「店可能变了」：classes-live.js（目录）和 nav.js（顶栏业务页）都听这个事件自己重读。
  function storeChanged(phase) {
    var ev = null;
    try { ev = new CustomEvent("artifact:store-changed", { detail: { source: "catalog-compose", phase: phase || "done" } }); } catch (e) { ev = null; }
    if (ev && typeof window.dispatchEvent === "function") { window.dispatchEvent(ev); return; }
    if (window.CLASSES_LIVE && window.CLASSES_LIVE.load) window.CLASSES_LIVE.load();
    if (window.PAGE_NAV && window.PAGE_NAV.load) window.PAGE_NAV.load();
  }

  /* ---------- @ harness（交互对齐 app.js 的 utter 输入） ---------- */
  function wireTalk() {
    var $ = function (id) { return document.getElementById(id); };
    var form = $("utter-form"), input = $("utter-input"), submit = $("utter-submit");
    var hl = $("utter-highlight"), menu = $("mention-menu"), note = $("utter-note");
    var menuOpen = false, ignoreDocUntil = 0;

    function byId(id) { return HARNESSES.filter(function (h) { return h.id === id; })[0]; }

    function firstMention(val) {
      var re = /@([A-Za-z0-9][\w.-]*)/g, m;
      while ((m = re.exec(val))) {
        var key = m[1].toLowerCase();
        for (var i = 0; i < HARNESSES.length; i++) {
          var h = HARNESSES[i];
          var end = m.index + m[0].length;
          // 多词名（如「Grok Bot」）：整名命中，且后面不再紧跟名字字符
          var fullEnd = m.index + 1 + h.name.length;
          var full = val.slice(m.index + 1, fullEnd).toLowerCase();
          if (full === h.name.toLowerCase() && !/[\w.-]/.test(val.charAt(fullEnd))) {
            return { start: m.index, end: fullEnd, hit: h };
          }
          if (key === h.name.toLowerCase() || key === h.id || (h.aliases || []).indexOf(key) >= 0) {
            return { start: m.index, end: end, hit: h };
          }
        }
      }
      return null;
    }

    function paint() {
      var val = input.value;
      input.closest(".utter-field").classList.toggle("has-text", !!val);
      submit.disabled = !val.trim();
      var f = val ? firstMention(val) : null;
      if (!f) hl.textContent = val;
      else hl.innerHTML = esc(val.slice(0, f.start)) + '<span class="mention-primary">' +
        esc(val.slice(f.start, f.end)) + "</span>" + esc(val.slice(f.end));
      hl.scrollLeft = input.scrollLeft;
    }

    function positionMenu() {
      var rect = input.closest(".utter-field").getBoundingClientRect();
      var width = Math.max(rect.width, 220);
      var left = Math.min(rect.left, window.innerWidth - width - 8);
      menu.style.left = Math.max(8, left) + "px";
      menu.style.width = width + "px";
      // 对话框在下方，空间不够就向上展开
      var h = menu.offsetHeight || 100;
      menu.style.top = (rect.bottom + 6 + h > window.innerHeight - 8 ? Math.max(8, rect.top - 6 - h) : rect.bottom + 6) + "px";
    }

    function hideMenu() {
      menuOpen = false; menu.hidden = true; menu.innerHTML = ""; menu.dataset.active = "-1";
      input.setAttribute("aria-expanded", "false");
    }

    function showMenu(q) {
      q = String(q || "").toLowerCase();
      var items = MENU.filter(function (h) { return !q || h.name.toLowerCase().indexOf(q) >= 0 || h.id.indexOf(q) >= 0; });
      if (!items.length) { hideMenu(); return; }
      menu.innerHTML = items.map(function (h) {
        return '<div class="mention-item" role="option" tabindex="-1" data-id="' + esc(h.id) +
          '" aria-selected="false"><span class="mention-name">@' + esc(h.name) + "</span></div>";
      }).join("");
      menu.hidden = false; menu.dataset.active = "-1"; menuOpen = true;
      input.setAttribute("aria-expanded", "true");
      positionMenu();
    }

    function queryAtCaret() {
      var val = input.value;
      var pos = input.selectionStart != null ? input.selectionStart : val.length;
      var before = val.slice(0, pos), at = before.lastIndexOf("@");
      if (at < 0) return null;
      var frag = before.slice(at + 1);
      if (/\s/.test(frag)) return null;
      var f = firstMention(val);
      if (f && f.end <= at) return null; // 只有第一个 @ 是助手
      return frag;
    }

    function insertMention(h) {
      if (!h) return;
      ignoreDocUntil = Date.now() + 400;
      var val = input.value;
      var pos = input.selectionStart != null ? input.selectionStart : val.length;
      var before = val.slice(0, pos), after = val.slice(pos), at = before.lastIndexOf("@");
      if (at < 0) return;
      input.value = before.slice(0, at) + "@" + h.name + " " + after;
      var caret = at + h.name.length + 2;
      hideMenu(); input.focus(); input.setSelectionRange(caret, caret); paint();
    }

    // 没有可派发的助手时，说明行保持安装提示，不随输入清空。
    function clearNote() {
      if (note.dataset.kind === "pending") return; // 任务还在跑：不因打字丢掉「已交给 … 处理…」
      if (installTip) {
        if (note.textContent !== installTip || note.dataset.kind) setNote(installTip);
        return;
      }
      if (!note.textContent) return;
      note.textContent = ""; note.removeAttribute("data-kind");
    }

    function sync() {
      clearNote(); paint();
      var q = queryAtCaret();
      if (q != null) showMenu(q); else hideMenu();
    }

    function moveActive(d) {
      var items = menu.querySelectorAll(".mention-item");
      if (!items.length) return;
      var idx = Number(menu.dataset.active);
      idx = idx < 0 ? (d > 0 ? 0 : items.length - 1) : (idx + d + items.length) % items.length;
      menu.dataset.active = String(idx);
      items.forEach(function (el, i) { el.setAttribute("aria-selected", i === idx ? "true" : "false"); });
    }

    input.addEventListener("input", sync);
    input.addEventListener("click", sync);
    input.addEventListener("scroll", paint);
    input.addEventListener("keyup", function (e) {
      if (["ArrowDown", "ArrowUp", "Enter", "Escape", "Tab"].indexOf(e.key) >= 0) return;
      sync();
    });
    input.addEventListener("keydown", function (e) {
      if (!menuOpen) return;
      if (e.key === "ArrowDown") { e.preventDefault(); moveActive(1); }
      else if (e.key === "ArrowUp") { e.preventDefault(); moveActive(-1); }
      else if (e.key === "Escape") { e.preventDefault(); hideMenu(); }
      else if (e.key === "Enter" || e.key === "Tab") {
        var el = menu.querySelector('.mention-item[aria-selected="true"]');
        if (el) { e.preventDefault(); insertMention(byId(el.dataset.id)); }
      }
    });
    menu.addEventListener("pointerdown", function (e) {
      var item = e.target.closest(".mention-item");
      if (!item) return;
      e.preventDefault();
      insertMention(byId(item.dataset.id));
    });
    document.addEventListener("pointerdown", function (e) {
      if (!menuOpen || Date.now() < ignoreDocUntil) return;
      if (e.target.closest("#mention-menu") || e.target.closest(".utter-field")) return;
      hideMenu();
    }, true);
    window.addEventListener("resize", function () { if (menuOpen) positionMenu(); });

    function setNote(msg, kind) {
      note.textContent = msg || "";
      if (kind) note.dataset.kind = kind;
      else note.removeAttribute("data-kind");
    }

    onScan = function () {
      if (installTip && !note.textContent) setNote(installTip);
      else if (!installTip && note.textContent === NO_DISPATCHABLE_MESSAGE) setNote("");
      paintSteps();
    };

    var SOFT_TIMEOUT_MS = 6 * 60 * 1000;
    var POLL_MS = 2000;
    var PROGRESS_EVERY = 5; // 运行中每 5 次轮询（约 10 秒）让目录／顶栏重读一次，助手边写边出现

    form.addEventListener("submit", function (e) {
      e.preventDefault();
      hideMenu();
      var raw = input.value.trim();
      if (!raw) return;
      var f = firstMention(raw);
      var who = f ? f.hit.name : (defaultName || GENERIC_DEFAULT);
      var harnessId = f ? f.hit.id : undefined; // 不 @ 时不传，由服务端选第一个能派发的
      if (previewMode) {
        setNote("这是预览：店里已有数据，这次不会派发，也不会写进这份店。店为空时" +
          (f ? "会发给 " + who
            : "默认发给这台机器上第一个能派发的助手" + (defaultName ? "（现在是 " + defaultName + "）" : "")) +
          "，并自动带上平台 MCP 和 skill。", "unwired");
        return;
      }
      if (!apiBase()) {
        setNote("平台接口还没接上派发。", "err");
        return;
      }
      submit.disabled = true;
      setNote("已交给 " + who + " 处理…", "pending");
      var body = { utterance: raw };
      if (harnessId) body.harnessId = harnessId;
      api("/harnesses/dispatch", { method: "POST", body: JSON.stringify(body) }).then(function (res) {
        var jobId = res && res.jobId;
        var label = (res && res.harness && (res.harness.name || res.harness.id)) || who;
        if (!jobId) {
          submit.disabled = !input.value.trim();
          setNote("派发没有返回任务编号。", "err");
          return;
        }
        input.value = "";
        submit.disabled = true;
        hideMenu();
        paint();
        setNote("已交给 " + label + " 处理…", "pending");
        var t0 = Date.now();
        var softShown = false;
        var polls = 0;
        function applyJob(job) {
          var status = job && job.status;
          if (status === "done") {
            var msg = (job && job.message) ? String(job.message).trim() : "";
            // 说明写在常驻输入框里：空态→有内容重画目录时不会丢。
            setNote(msg || ("已交给 " + label + " 处理完成。"), "ok");
            submit.disabled = !input.value.trim();
            storeChanged("done");
            return true;
          }
          if (status === "error") {
            var err = (job && (job.error || job.message)) ? String(job.error || job.message) : "任务失败";
            setNote(err, "err");
            submit.disabled = !input.value.trim();
            storeChanged("error"); // 失败前可能已写了一部分
            return true;
          }
          polls += 1;
          if (polls % PROGRESS_EVERY === 0) storeChanged("progress");
          if (!softShown && Date.now() - t0 >= SOFT_TIMEOUT_MS) {
            softShown = true;
            var alive = job && job.alive;
            setNote(
              "已交给 " + label + " 处理较久（超过约 6 分钟）" +
              (alive === false ? "，进程状态不明，仍在等待结果。" : "，任务仍在跑。"),
              "pending"
            );
          }
          return false;
        }
        function poll() {
          api("/harnesses/jobs/" + encodeURIComponent(jobId)).then(function (job) {
            if (applyJob(job)) return;
            setTimeout(poll, POLL_MS);
          }).catch(function (err) {
            setNote("查询任务失败：" + (err && err.message ? err.message : String(err)), "err");
            submit.disabled = !input.value.trim();
          });
        }
        setTimeout(poll, POLL_MS);
      }).catch(function (err) {
        submit.disabled = !input.value.trim();
        setNote((err && err.message) ? err.message : String(err), "err");
      });
    });

    paint();
  }

  window.CLASSES_EMPTY = {
    render: render, clear: clear, daily: daily, isPreview: isPreview,
    mode: function () { return mode; },
    PLACEHOLDER: PLACEHOLDER, DAILY_PLACEHOLDER: DAILY_PLACEHOLDER,
  };
})();

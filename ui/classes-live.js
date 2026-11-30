// 「全部类」现网目录页：读对照 API（GET /classes + GET /artifacts），按统一规则从店里实际有的属性选板子。
// 不读 data.js、不读 ontology-smoke/*/extract.json；不写死任何店的类名/岗位/阻塞条数。
// 规则（与冒烟约定一致）：
//   卡片  —— 店里有类就出「全部类」：counts + 少量实例名；点开在本页列出该类全部实例。
//   状态行 —— 任务类里 status=阻塞 → 「阻塞事由」（blocker.who / condition / summary，没写就写明没写）；
//            信号只有在对象上真有读数时才出状态行（只挂了信号名、没有读数 → 不出）。
//   表    —— 有任务类 → 任务状态表（全量）；有审查记录类 → 最近复核表（全量，按时间倒序）。
//   树    —— 只在无状态的类之间存在「每个实例都指向同一父类」的完整引用时才出，按传递约简连成层级。
// 平台约定类名（任务申报 / 审查）是平台级常量，不是某个店的数据。
// 输入框（2026-11-24）：有内容时 render() 让 classes-empty.js 把同一个输入框以日常模式挂在标题下面；
// 店变了（artifact:store-changed，派发完成／进行中都会发）就重读，晚到的旧结果不会盖掉新的。
(function () {
  "use strict";
  var TASK_CLASS = "任务";
  var REVIEW_CLASS = "审查记录";
  var UNCLASSIFIED = "未分类";
  var NAMES_ON_CARD = 3;

  // 状态归一：中英两套写法都认。四态之外的原样显示，排在最后。
  var STATUS = {
    "阻塞": { lv: "bad", rank: 0, label: "阻塞" }, blocked: { lv: "bad", rank: 0, label: "阻塞" },
    "进行中": { lv: "live", rank: 1, label: "进行中" }, doing: { lv: "live", rank: 1, label: "进行中" },
    "暂停": { lv: "warn", rank: 2, label: "暂停" }, paused: { lv: "warn", rank: 2, label: "暂停" },
    "完成": { lv: "ok", rank: 3, label: "完成" }, done: { lv: "ok", rank: 3, label: "完成" },
  };
  var LAMP = { green: ["ok", "绿"], yellow: ["warn", "黄"], amber: ["warn", "黄"], red: ["bad", "红"], grey: ["", "灰"], gray: ["", "灰"] };
  // 常见属性键的中文表头（平台级；没在表里的键原样显示）
  var LABEL = {
    status: "状态", summary: "一句话", description: "描述", result: "结果", start: "开始", end: "结束",
    at: "时间", basis: "依据", from: "原灯", to: "灯", code: "代号", short: "简称", next_step: "下一步", next: "下一步",
  };
  var HIDDEN_KEYS = { "class": 1, board: 1, order: 1, sourceItem: 1, botId: 1 };

  var $ = function (s) { return document.querySelector(s); };
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function apiBase() { return String(window.ARTIFACT_API || "").replace(/\/$/, ""); }
  function getJSON(path) {
    return fetch(apiBase() + path, { cache: "no-store" }).then(function (r) {
      if (!r.ok) throw new Error(path + " → HTTP " + r.status);
      return r.json();
    }).then(function (d) {
      if (d && d.ok === false) throw new Error(path + " → " + (d.error || "接口返回失败"));
      return d;
    });
  }
  function first(o, keys) {
    for (var i = 0; i < keys.length; i++) {
      var v = o[keys[i]];
      if (v != null && String(v).trim() !== "") return v;
    }
    return "";
  }
  function st(v) { return STATUS[String(v || "").trim()] || null; }
  function fmtStatusCounts(counts) {
    return Object.keys(counts || {}).map(function (k) { return [k, counts[k]]; })
      .sort(function (a, b) { return ((st(a[0]) || { rank: 9 }).rank) - ((st(b[0]) || { rank: 9 }).rank); })
      .map(function (p) { return esc((st(p[0]) || { label: p[0] }).label) + " " + p[1]; }).join(" · ");
  }

  // ---------- 数据模型 ----------
  function model(classesResp, artsResp) {
    var arts = artsResp.artifacts || [];
    var byRef = {};
    arts.forEach(function (a) { byRef[a.reference] = a; });
    var byClass = {};
    arts.forEach(function (a) {
      var cls = (a.classes && a.classes.length) ? a.classes : [UNCLASSIFIED];
      cls.forEach(function (c) { (byClass[c] = byClass[c] || []).push(a); });
    });
    var classes = (classesResp.items || []).map(function (it) {
      return { name: it.name, count: it.count != null ? it.count : (it.instances || []).length, status: it.status || {}, instances: it.instances || [] };
    });
    if (byClass[UNCLASSIFIED] && !classes.some(function (c) { return c.name === UNCLASSIFIED; })) {
      classes.push({ name: UNCLASSIFIED, count: byClass[UNCLASSIFIED].length, status: {}, instances: byClass[UNCLASSIFIED], synthetic: true });
    }
    classes.sort(function (a, b) { return b.count - a.count || a.name.localeCompare(b.name, "zh"); });
    function classOf(ref) { var a = byRef[ref]; return a && a.classes && a.classes.length === 1 ? a.classes[0] : null; }
    // 某类实例上「值是另一个对象 reference」的属性 → 目标类与覆盖率
    function refProps(cls) {
      var xs = byClass[cls] || [], out = {};
      xs.forEach(function (a) {
        var o = a.ontology || {};
        Object.keys(o).forEach(function (k) {
          if (HIDDEN_KEYS[k] || typeof o[k] !== "string" || !byRef[o[k]]) return;
          var tc = classOf(o[k]);
          if (!tc || tc === cls) return;
          var e = out[k] = out[k] || { key: k, target: {}, n: 0 };
          e.n++; e.target[tc] = (e.target[tc] || 0) + 1;
        });
      });
      return Object.keys(out).map(function (k) {
        var e = out[k], tcs = Object.keys(e.target);
        return { key: k, target: tcs.length === 1 ? tcs[0] : null, full: tcs.length === 1 && e.n === xs.length, n: e.n, total: xs.length };
      });
    }
    return { arts: arts, byRef: byRef, byClass: byClass, classes: classes, refProps: refProps,
      name: function (ref) { return byRef[ref] ? byRef[ref].name : ref; } };
  }

  // ---------- 选板 ----------
  function selectBoards(m) {
    var boards = [];
    if (m.classes.length) boards.push({ kind: "cards", title: "全部类" });

    var tasks = m.byClass[TASK_CLASS] || [];
    var blocked = tasks.filter(function (a) { var s = st((a.ontology || {}).status); return s && s.lv === "bad"; });
    if (blocked.length) boards.push({ kind: "blockers", rows: blocked, title: "阻塞事由" });

    var readings = signalReadings(m);
    if (readings.length) boards.push({ kind: "signals", rows: readings, title: "信号读数" });

    var tree = buildTree(m);
    if (tree) boards.push({ kind: "tree", tree: tree, title: tree.chain.join(" → ") });

    if (tasks.length) boards.push({ kind: "tasks", rows: tasks, title: "任务状态" });

    var reviews = m.byClass[REVIEW_CLASS] || [];
    if (reviews.length) boards.push({ kind: "reviews", rows: reviews, title: "最近复核" });
    return boards;
  }

  // 读数只认对象自身带的值：ontology[信号名] 为数字，或 ontology.readings[信号名]。只挂信号名不算读数。
  function signalReadings(m) {
    var rows = [];
    m.arts.forEach(function (a) {
      var o = a.ontology || {}, rd = o.readings && typeof o.readings === "object" ? o.readings : {};
      (a.signals || []).forEach(function (s) {
        var v = rd[s] != null ? rd[s] : o[s];
        if (v != null && v !== "" && typeof v !== "object") rows.push({ a: a, signal: s, value: v });
      });
    });
    return rows;
  }

  // 树：只取没有状态分布、且不单独出表的类；边 = 子类每个实例都指向同一父类；做传递约简。
  function buildTree(m) {
    var excluded = {}; excluded[TASK_CLASS] = 1; excluded[REVIEW_CLASS] = 1; excluded[UNCLASSIFIED] = 1;
    var cand = m.classes.filter(function (c) { return !excluded[c.name] && !Object.keys(c.status).length; }).map(function (c) { return c.name; });
    var isCand = {}; cand.forEach(function (c) { isCand[c] = 1; });
    var parents = {};
    cand.forEach(function (c) {
      m.refProps(c).forEach(function (p) {
        if (p.full && isCand[p.target]) (parents[c] = parents[c] || []).push(p);
      });
    });
    function reaches(from, to, seen) {
      seen = seen || {};
      if (seen[from]) return false; seen[from] = 1;
      return (parents[from] || []).some(function (p) { return p.target === to || reaches(p.target, to, seen); });
    }
    var parentOf = {};
    Object.keys(parents).forEach(function (c) {
      var ps = parents[c].filter(function (p) {
        return !parents[c].some(function (q) { return q !== p && q.target !== p.target && reaches(q.target, p.target); });
      });
      var uniq = {}; ps.forEach(function (p) { uniq[p.target] = uniq[p.target] || p; });
      var keys = Object.keys(uniq);
      if (keys.length === 1) parentOf[c] = uniq[keys[0]];
    });
    var children = {};
    Object.keys(parentOf).forEach(function (c) { (children[parentOf[c].target] = children[parentOf[c].target] || []).push(c); });
    var roots = Object.keys(children).filter(function (c) { return !parentOf[c]; });
    if (!roots.length) return null;
    // 取最深的一条根（层级最多），平局取实例多的
    function depth(c) { return 1 + Math.max.apply(null, [0].concat((children[c] || []).map(depth))); }
    roots.sort(function (a, b) { return depth(b) - depth(a) || (m.byClass[b] || []).length - (m.byClass[a] || []).length; });
    var root = roots[0], chain = [root], edges = [], cur = root;
    while (children[cur] && children[cur].length) {
      var nxt = children[cur].slice().sort(function (a, b) { return depth(b) - depth(a); })[0];
      edges.push(nxt + "都挂在一个" + cur + "下");
      chain.push(nxt); cur = nxt;
    }
    return { root: root, chain: chain, children: children, parentOf: parentOf, edgesText: edges.join("、每个") };
  }

  // ---------- 渲染 ----------
  function board(b, body) {
    return '<section class="board" data-board="' + esc(b.kind) + '"><div class="board-head"><h2>' + esc(b.title) +
      "</h2></div>" + body + "</section>";
  }

  function renderCards(m) {
    return '<div class="entries" id="class-cards">' + m.classes.map(function (c) {
      var xs = m.byClass[c.name] || c.instances || [];
      var names = xs.slice(0, NAMES_ON_CARD).map(function (a) { return esc(a.name); }).join("、");
      var foot = fmtStatusCounts(c.status) || "共 " + c.count + " 个";
      return '<div class="entry" role="button" tabindex="0" aria-expanded="false" aria-controls="class-detail" data-class="' + esc(c.name) + '">' +
        '<div class="entry-kind">类</div><div class="entry-name">' + esc(c.name) + "</div>" +
        '<div class="entry-num">' + c.count + "</div>" +
        '<p class="entry-text">' + (names || '<span class="muted">还没有实例</span>') + (xs.length > NAMES_ON_CARD ? " …" : "") + "</p>" +
        '<div class="entry-foot">' + foot + "</div></div>";
    }).join("") + '</div><div id="class-detail" class="class-detail" hidden></div>';
  }

  function propCell(m, k, v) {
    if (v == null || v === "") return "";
    if (typeof v === "string" && m.byRef[v]) return esc(m.name(v));
    if (k === "status") return esc((st(v) || { label: v }).label);
    if (typeof v === "object") return esc(JSON.stringify(v));
    return esc(v);
  }

  function renderClassDetail(m, cls) {
    var xs = (m.byClass[cls] || []).slice().sort(function (a, b) {
      var oa = (a.ontology || {}).order, ob = (b.ontology || {}).order;
      return (oa == null ? 1e9 : oa) - (ob == null ? 1e9 : ob) || String(a.name).localeCompare(String(b.name), "zh");
    });
    // 列：引用属性（按目标类命名）+ status，只取至少一半实例都有的
    var refs = m.refProps(cls).filter(function (p) { return p.target && p.n * 2 >= p.total; });
    var hasStatus = xs.some(function (a) { return (a.ontology || {}).status; });
    var hasSignals = xs.some(function (a) { return (a.signals || []).length; });
    var head = "<th>名称</th>" + refs.map(function (p) { return "<th>" + esc(p.target) + "</th>"; }).join("") +
      (hasStatus ? "<th>状态</th>" : "") + (hasSignals ? "<th>信号</th>" : "") + "<th>Reference</th>";
    var rows = xs.map(function (a) {
      var o = a.ontology || {};
      return "<tr><td>" + esc(a.name) + "</td>" + refs.map(function (p) { return "<td>" + propCell(m, p.key, o[p.key]) + "</td>"; }).join("") +
        (hasStatus ? '<td class="nowrap">' + statusCell(o.status) + "</td>" : "") +
        (hasSignals ? "<td>" + esc((a.signals || []).join("、")) + "</td>" : "") +
        '<td class="ref">' + esc(a.reference) + "</td></tr>";
    }).join("");
    return '<div class="board-head detail-head"><h2>' + esc(cls) + '<span class="muted"> · ' + xs.length + ' 个实例</span></h2>' +
      '<button type="button" class="detail-close" aria-label="收起">收起</button></div>' +
      '<div class="panel"><table><thead><tr>' + head + "</tr></thead><tbody>" + rows + "</tbody></table></div>";
  }

  function statusCell(v) {
    if (!v) return "";
    var s = st(v);
    return '<span class="dot ' + (s ? s.lv : "") + '"></span>' + esc(s ? s.label : v);
  }

  function renderBlockers(m, rows) {
    return '<div class="panel">' + rows.map(function (a) {
      var o = a.ontology || {}, bl = o.blocker && typeof o.blocker === "object" ? o.blocker : {};
      var who = first(bl, ["who"]), cond = first(bl, ["condition", "until"]);
      var reason = first(bl, ["summary", "reason"]) || first(o, ["阻塞事由"]);
      var line = first(o, ["一句话描述", "summary", "description"]);
      var read;
      if (cond || who) read = esc(cond || "没写继续条件") + (who ? '<span class="muted">（等 ' + esc(who) + "）</span>" : '<span class="muted">（没写等谁）</span>');
      else read = '<span class="muted">没写等谁、也没写继续条件</span>';
      var owner = m.refProps(TASK_CLASS).filter(function (p) { return p.full; })
        .map(function (p) { return o[p.key] ? esc(p.target) + " · " + esc(m.name(o[p.key])) : ""; }).filter(Boolean).join("　");
      return '<div class="srow"><span class="sname"><span class="dot bad"></span>' + esc(a.name) + "</span>" +
        '<span><span class="sread">' + read + "</span>" +
        (reason ? '<div class="snote">' + esc(reason) + "</div>" : "") +
        (line && line !== reason ? '<div class="snote">' + esc(line) + "</div>" : "") +
        (owner ? '<div class="sextra">' + owner + "</div>" : "") + "</span></div>";
    }).join("") + "</div>";
  }

  function renderSignals(m, rows) {
    return '<div class="panel">' + rows.map(function (r) {
      return '<div class="srow"><span class="sname"><span class="dot"></span>' + esc(r.a.name) + "</span>" +
        '<span><span class="sread">' + esc(r.signal) + " · " + esc(r.value) + "</span></span></div>";
    }).join("") + "</div>";
  }

  function renderTree(m, t) {
    var tasks = m.byClass[TASK_CLASS] || [];
    var taskRefKeys = m.refProps(TASK_CLASS).filter(function (p) { return p.target === t.root; }).map(function (p) { return p.key; });
    function kids(cls, parentRef) {
      var p = t.parentOf[cls];
      return (m.byClass[cls] || []).filter(function (a) { return (a.ontology || {})[p.key] === parentRef; })
        .sort(function (a, b) { return ((a.ontology || {}).order || 0) - ((b.ontology || {}).order || 0); });
    }
    function leafLabel(a) {
      var o = a.ontology || {};
      return (o.code ? '<span class="tc">' + esc(o.code) + "</span>" : "") + "<b>" + esc(a.name) + "</b>";
    }
    function sub(cls, parentRef, lvl) {
      return (t.children[cls] || []).map(function (cc) {
        var ks = kids(cc, parentRef);
        if (!ks.length) return "";
        return '<div class="tgroup"><div class="tlabel">' + esc(cc) + " · " + ks.length + "</div>" + ks.map(function (k) {
          var inner = sub(cc, k.reference, lvl + 1);
          return inner
            ? '<details class="tnode"' + (lvl < 1 ? " open" : "") + '><summary class="tleaf">' + leafLabel(k) + "</summary>" + inner + "</details>"
            : '<div class="tleaf">' + leafLabel(k) + "</div>";
        }).join("") + "</div>";
      }).join("");
    }
    var roots = (m.byClass[t.root] || []).slice().sort(function (a, b) { return ((a.ontology || {}).order || 0) - ((b.ontology || {}).order || 0); });
    return '<div class="panel tree">' + roots.map(function (r, i) {
      var counts = {};
      if (taskRefKeys.length) tasks.forEach(function (x) {
        if (taskRefKeys.some(function (k) { return (x.ontology || {})[k] === r.reference; })) {
          var s = (x.ontology || {}).status || "未写状态"; counts[s] = (counts[s] || 0) + 1;
        }
      });
      var note = fmtStatusCounts(counts);
      var title = first(r.ontology || {}, ["title"]);
      return '<details class="troot"' + (i < 2 ? " open" : "") + "><summary>" + esc(r.name) +
        '<span class="muted">' + (title ? esc(title) + " · " : "") + (note ? TASK_CLASS + " " + note : "") + "</span></summary>" +
        (sub(t.root, r.reference, 0) || '<div class="tgroup tleaf muted">下面还没有挂东西</div>') + "</details>";
    }).join("") + "</div>";
  }

  function renderTasks(m, rows) {
    var refs = m.refProps(TASK_CLASS).filter(function (p) { return p.full; });
    var sorted = rows.slice().sort(function (x, y) {
      var a = st((x.ontology || {}).status), b = st((y.ontology || {}).status);
      return (a ? a.rank : 9) - (b ? b.rank : 9);
    });
    return '<div class="panel"><table><thead><tr><th>名称</th>' + refs.map(function (p) { return "<th>" + esc(p.target) + "</th>"; }).join("") +
      "<th>状态</th><th>一句话</th><th>下一步</th></tr></thead><tbody>" + sorted.map(function (a) {
        var o = a.ontology || {};
        return "<tr><td>" + esc(a.name) + "</td>" + refs.map(function (p) { return '<td class="nowrap">' + propCell(m, p.key, o[p.key]) + "</td>"; }).join("") +
          '<td class="nowrap">' + (statusCell(o.status) || '<span class="muted">没写</span>') + "</td>" +
          "<td>" + esc(first(o, ["一句话描述", "summary", "description"])) + "</td>" +
          (function (nx) { return '<td class="clip"><div class="clamp" title="' + esc(nx) + '">' + esc(nx) + "</div></td>"; })(first(o, ["下一步", "next_step", "next"])) + "</tr>";
      }).join("") + "</tbody></table></div>";
  }

  function renderReviews(m, rows) {
    var refs = m.refProps(REVIEW_CLASS).filter(function (p) { return p.full; });
    var sorted = rows.slice().sort(function (x, y) { return String((y.ontology || {}).at || "").localeCompare(String((x.ontology || {}).at || "")); });
    function lamp(v) {
      if (!v) return "";
      var l = LAMP[String(v).toLowerCase()];
      return '<span class="dot ' + (l ? l[0] : "") + '"></span>' + esc(l ? l[1] : v);
    }
    return '<div class="panel"><table><thead><tr><th>' + esc(LABEL.at) + "</th>" + refs.map(function (p) { return "<th>" + esc(p.target) + "</th>"; }).join("") +
      "<th>" + LABEL.to + "</th><th>" + LABEL.basis + "</th></tr></thead><tbody>" + sorted.map(function (a) {
        var o = a.ontology || {};
        return '<tr><td class="tnum">' + esc(o.at || "") + "</td>" + refs.map(function (p) { return '<td class="nowrap">' + propCell(m, p.key, o[p.key]) + "</td>"; }).join("") +
          '<td class="nowrap">' + (o.from && o.from !== o.to ? lamp(o.from) + ' <span class="muted">→</span> ' : "") + lamp(o.to) + "</td>" +
          "<td>" + esc(o.basis || a.name) + "</td></tr>";
      }).join("") + "</tbody></table></div>";
  }

  function render(m) {
    var boards = selectBoards(m);
    window.CLASSES_LIVE_BOARDS = boards.map(function (b) { return { kind: b.kind, title: b.title, rows: b.rows ? b.rows.length : undefined }; });
    var R = {
      cards: function () { return renderCards(m); },
      blockers: function (b) { return renderBlockers(m, b.rows); },
      signals: function (b) { return renderSignals(m, b.rows); },
      tree: function (b) { return renderTree(m, b.tree); },
      tasks: function (b) { return renderTasks(m, b.rows); },
      reviews: function (b) { return renderReviews(m, b.rows); },
    };
    clearEmptyChrome();
    var E = window.CLASSES_EMPTY;
    if (E && E.daily) E.daily(); // 日常输入框：标题下、看板上
    $("#catalog-sub").textContent = "";
    $("#catalog-root").removeAttribute("aria-busy");
    $("#catalog-root").innerHTML = boards.map(function (b) { return board(b, R[b.kind](b)); }).join("");
    wireCards(m);
  }

  function wireCards(m) {
    var detail = $("#class-detail");
    if (!detail) return;
    var open = null;
    function setOpen(cls) {
      open = cls;
      document.querySelectorAll("#class-cards .entry").forEach(function (el) {
        var on = el.dataset.class === cls;
        el.setAttribute("aria-expanded", on ? "true" : "false");
        el.classList.toggle("is-open", on);
      });
      if (!cls) { detail.hidden = true; detail.innerHTML = ""; history.replaceState(null, "", location.pathname + location.search); return; }
      detail.innerHTML = renderClassDetail(m, cls);
      detail.hidden = false;
      detail.querySelector(".detail-close").addEventListener("click", function () { setOpen(null); });
      history.replaceState(null, "", location.pathname + location.search + "#class=" + encodeURIComponent(cls));
      detail.scrollIntoView({ block: "nearest", behavior: "smooth" });
    }
    document.querySelectorAll("#class-cards .entry").forEach(function (el) {
      function toggle() { setOpen(open === el.dataset.class ? null : el.dataset.class); }
      el.addEventListener("click", toggle);
      el.addEventListener("keydown", function (e) { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } });
    });
    var hm = location.hash.match(/^#class=(.+)$/);
    if (hm) { var c = decodeURIComponent(hm[1]); if (m.byClass[c]) setOpen(c); }
  }

  // 有内容（或读失败）时：撤掉空态留下的 body 标记和 @ 浮层，真实看板上不留空态外观。
  function clearEmptyChrome() {
    var E = window.CLASSES_EMPTY;
    if (E && E.clear) E.clear();
    document.body.classList.remove("catalog-empty");
    if (document.body.dataset) delete document.body.dataset.catalogMode;
  }

  function fail(err) {
    clearEmptyChrome();
    // 已经挂着的输入框（比如任务刚结束）保留成日常模式，说明不丢；没挂过就不挂。
    var E = window.CLASSES_EMPTY;
    if (E && E.mode && E.mode() && E.daily) E.daily();
    var root = $("#catalog-root");
    root.removeAttribute("aria-busy");
    root.innerHTML = '<div class="panel load-error" role="alert"><h2>没读到店里的数据</h2><p>' + esc(err && err.message ? err.message : err) +
      '</p><p class="muted">接口：' + esc(apiBase() || "（未设置 ARTIFACT_API）") + '。页面不会用示意数据顶替。</p>' +
      '<button type="button" id="catalog-retry">重试</button></div>';
    $("#catalog-sub").textContent = "";
    $("#catalog-retry").addEventListener("click", function () { location.reload(); });
  }

  // 空态：两个接口都成功、没有真实类（synthetic「未分类」不算）且 0 个对象；或地址带 ?empty=1 预览（不改店）。
  // 接口失败走 fail()，加载中仍是骨架屏——都不进空态。
  // 有任何一个真实类、或任何一个对象，就不是空的。
  function isEmptyStore(m) {
    return !m.classes.some(function (c) { return !c.synthetic; }) && m.arts.length === 0;
  }
  // 只有两种情况进空态：店真为空；或地址明确带 ?empty=1（强制预览，绝不派发）。
  function wantsEmpty(m) {
    var E = window.CLASSES_EMPTY;
    if (!E) return false;
    return isEmptyStore(m) || E.isPreview() === true;
  }
  function renderEmpty(m) {
    window.CLASSES_LIVE_BOARDS = [];
    window.CLASSES_EMPTY.render({ preview: !isEmptyStore(m) });
  }

  var loadSeq = 0;
  function load() {
    if (!apiBase()) return fail(new Error("ARTIFACT_API 未设置"));
    var seq = ++loadSeq;
    Promise.all([getJSON("/classes"), getJSON("/artifacts")])
      .then(function (r) {
        if (seq !== loadSeq) return; // 有更新的一次读取在路上
        var m = model(r[0], r[1]);
        if (wantsEmpty(m)) return renderEmpty(m);
        render(m);
      })
      .catch(function (err) { if (seq === loadSeq) fail(err); });
  }

  window.CLASSES_LIVE = { load: load, model: model, isEmptyStore: isEmptyStore, wantsEmpty: wantsEmpty };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", load);
  else load();
  window.addEventListener("artifact:store-changed", function () { load(); });
})();

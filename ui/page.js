/* 业务页宿主：按 ?ref= 从店里取 Page，按 brick 挂内容。
 * brick=agent-board → AGENT_BOARD.mount；brick=canvas → parts 里的 view / text-card。
 * 页内只读展示。canvas 空页给回全部类的入口；agent-board（七岗看板）不放对话栏。不写死导航。
 * 页不在店里（2026-11-24）：显示同一个输入框（说的话带上这个 ref，由助手决定建不建），并给一条回「全部类」的路；
 * 不自动插入任何页（包括 page://agent），不要求店里有岗位看板。建好后 artifact:store-changed 会让本页重读。
 */
(function () {
  "use strict";

  function apiBase() {
    try {
      if (window.REGISTRY && window.REGISTRY.apiBase) return String(window.REGISTRY.apiBase).replace(/\/$/, "");
    } catch (e) {}
    return String(window.ARTIFACT_API || "http://127.0.0.1:8770").replace(/\/$/, "");
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  async function request(method, path, body) {
    const opts = { method, headers: {} };
    if (body !== undefined) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const res = await fetch(apiBase() + path, opts);
    let data = {};
    try { data = await res.json(); } catch (e) { data = {}; }
    if (!res.ok || data.ok === false) throw new Error(data.error || ("HTTP " + res.status));
    return data;
  }

  const API = {
    get: (path) => request("GET", path),
    post: (path, body) => request("POST", path, body || {}),
  };

  function pageRef() {
    return (new URLSearchParams(location.search).get("ref") || "").trim();
  }

  let current = null;
  let missing = false;

  // app.js 的输入框派发时带上这页（以及它在不在店里），给助手当上下文。
  function dispatchContext() {
    const ref = pageRef();
    return ref ? { pageRef: ref, pageMissing: missing } : null;
  }

  function setUtterVisible(show) {
    const wrap = document.getElementById("page-utter");
    if (wrap) wrap.hidden = !show;
    document.body.dataset.brick = show ? "canvas" : "agent-board";
  }

  function setHead(page) {
    document.title = page.name || "业务页";
    const h1 = document.getElementById("page-title");
    if (h1) h1.textContent = page.name || "";
    setUtterVisible(page.brick !== "agent-board");
  }

  async function renderBody(page) {
    const root = document.getElementById("page-root");
    if (!root) return;
    if (page.brick === "agent-board") {
      if (!window.AGENT_BOARD) {
        root.innerHTML = '<p class="muted">看板脚本没有加载。</p>';
        return;
      }
      // 看板自己走 /work-items、/lamps、/reviews、/structure；这里不再拉全店。
      window.AGENT_BOARD.mount(root, page, API);
      return;
    }
    const parts = Array.isArray(page.parts) ? page.parts : [];
    if (!parts.length) {
      root.innerHTML = '<section class="card"><p class="muted empty">这页还是空的。<a href="index.html#classes">回全部类</a>说一句话。</p></section>';
      return;
    }
    root.innerHTML = parts.map((p, i) => {
      if (p && (p.type === "view") && (p.ref || p.reference)) {
        return '<div class="page-view-slot" data-i="' + i + '"></div>';
      }
      if (p && p.type === "text-card") {
        return '<section class="card"><h2>' + esc(p.title || "") + '</h2><div class="sub">' + esc(p.body || "") + "</div></section>";
      }
      return '<section class="card"><p class="muted">未支持零件「' + esc((p && p.type) || "") + "」</p></section>";
    }).join("");
    const slots = Array.from(root.querySelectorAll(".page-view-slot"));
    if (!slots.length || !window.VIEWS || !window.VIEWS.mountViewRefs) return;
    await Promise.all(slots.map((el) => {
      const p = parts[Number(el.dataset.i)];
      return window.VIEWS.mountViewRefs(el, [p.ref || p.reference]);
    }));
  }

  async function load() {
    const root = document.getElementById("page-root");
    const ref = pageRef();
    if (!root) return;
    if (!ref) {
      root.innerHTML = '<p class="muted">打开业务页需要 ?ref=（例如 page.html?ref=page://agent）。</p>';
      return;
    }
    try {
      const data = await API.get("/pages/" + encodeURIComponent(ref));
      current = data.page;
    } catch (e) {
      current = null;
      const notFound = /not found|404/i.test(String(e && e.message ? e.message : e));
      if (!notFound) {
        root.innerHTML = '<p class="muted">这一页没读到：' + esc(e && e.message ? e.message : e) + "。</p>";
        return;
      }
      missing = true;
      document.title = "这一页还没有";
      const h1 = document.getElementById("page-title");
      if (h1) h1.textContent = "这一页还没有";
      setUtterVisible(true);
      root.innerHTML = '<section class="card page-missing"><p class="muted">店里还没有 <code>' + esc(ref) +
        '</code>。在上面说一句要什么样的页，助手会建出来；也可以回<a href="index.html#classes">全部类</a>说。</p></section>';
      return;
    }
    missing = false;
    try {
      setHead(current);
      await renderBody(current);
    } catch (e) {
      root.innerHTML = '<p class="muted">这一页加载出错：' + esc(e && e.message ? e.message : e) + "</p>";
    }
  }

  window.PAGE = { load: load, API: API, dispatchContext: dispatchContext };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", load);
  else load();
  window.addEventListener("artifact:store-changed", load);
})();

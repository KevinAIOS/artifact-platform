// 顶栏导航：从店里的 pages[]（GET /pages）动态列出业务页，不限数量。
// 静态 html 里只留「全部类」；业务页插在它前面。新建页面走 harness / MCP，顶栏不再放「＋」。
(function () {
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

  // 本页是否在根目录之下（例如 agent/index.html 跳转页）
  function rootPrefix() {
    const s = document.currentScript || document.querySelector('script[src*="nav.js"]');
    const src = s ? s.getAttribute("src") || "" : "";
    const m = src.match(/^((?:\.\.\/)*)/);
    return m ? m[1] : "";
  }
  const PREFIX = rootPrefix();

  function currentRef() {
    if (document.body.dataset.page !== "page") return null;
    return new URLSearchParams(location.search).get("ref");
  }

  function render(pages) {
    const nav = document.querySelector(".topbar .tabs");
    if (!nav) return;
    nav.querySelectorAll("[data-page-link], .nav-add").forEach((el) => el.remove()); // 兼容清掉旧缓存里的加号
    const anchor = nav.querySelector('a[href*="classes"]');
    const cur = currentRef();
    (pages || []).forEach((p) => {
      const a = document.createElement("a");
      a.href = PREFIX + (p.href || ("page.html?ref=" + encodeURIComponent(p.reference)));
      a.textContent = p.name || p.reference;
      a.title = p.reference;
      a.dataset.pageLink = p.reference;
      if (cur && (cur === p.reference || cur === p.id)) a.setAttribute("aria-current", "page");
      nav.insertBefore(a, anchor || null);
    });
    if (cur && anchor) anchor.removeAttribute("aria-current");
  }

  function load() {
    return fetch(apiBase() + "/pages")
      .then((r) => r.json())
      .then((data) => {
        const pages = (data && data.pages) || [];
        window.PAGE_NAV_LIST = pages;
        render(pages);
        return pages;
      })
      .catch(() => { render([]); return []; });
  }

  window.PAGE_NAV = { load: load, esc: esc };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", load);
  else load();
  window.addEventListener("artifact:store-changed", load);
})();

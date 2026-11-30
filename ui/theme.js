// 整页底色：读 store.theme.surface，挂到 <html data-surface>。
// 与单张 View 的 view.theme.surface 分开；dark 或不识别则不挂属性，保持默认黑底。
(function () {
  var SURFACES = {
    dark: "dark", black: "dark", "黑": "dark", "黑色": "dark", "黑底": "dark",
    light: "light", white: "light", "白": "light", "白色": "light", "白底": "light",
    ivory: "ivory", cream: "ivory", offwhite: "ivory", "off-white": "ivory",
    "off white": "ivory", "米白": "ivory", "米白色": "ivory",
  };

  function normalize(raw) {
    var s = String(raw || "").trim().toLowerCase();
    if (!s) return "";
    return SURFACES[s] || "";
  }

  function apply(surface) {
    var s = normalize(surface);
    var root = document.documentElement;
    if (s && s !== "dark") root.setAttribute("data-surface", s);
    else root.removeAttribute("data-surface");
    return s;
  }

  function apiBase() {
    try {
      if (window.REGISTRY && window.REGISTRY.apiBase) return String(window.REGISTRY.apiBase).replace(/\/$/, "");
    } catch (e) {}
    return String(window.ARTIFACT_API || "http://127.0.0.1:8770").replace(/\/$/, "");
  }

  function load() {
    return fetch(apiBase() + "/theme")
      .then(function (res) { return res.json().catch(function () { return {}; }); })
      .then(function (data) {
        var theme = (data && data.theme) || {};
        apply(theme.surface);
        return theme;
      })
      .catch(function () { return {}; });
  }

  window.PAGE_THEME = { normalize: normalize, apply: apply, load: load };
  load();
})();

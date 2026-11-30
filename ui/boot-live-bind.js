// UI → API 绑定（任何部署通用，原面板与隔离面板共用同一条规则）。
//
// 一个部署 = 一个进程拥有的一个店。UI 永远连「打开它的那台机器」上的 API：
// 同 hostname（127.0.0.1、Tailscale 主机名、局域网 IP 都一样），端口按 UI 端口推：
//   8766（原面板 UI）→ 8770（原面板 API）
//   8866（隔离 UI）  → 8870（隔离 API）
//   其他端口        → UI 端口 + 4；没有端口（80/443/file:）→ 8770
// 不读别处拷来的店文件，也不跨部署连别的 API。
// 例外只有显式覆盖：页面地址加 ?api=http://host:port（只在本页生效，不记住）。
(function () {
  var PORT_MAP = { "8766": "8770", "8866": "8870" };
  function apiPort(uiPort) {
    var p = String(uiPort || "");
    if (PORT_MAP[p]) return PORT_MAP[p];
    var n = Number(p);
    if (p && isFinite(n) && n > 0 && n + 4 <= 65535) return String(n + 4);
    return "8770";
  }
  var host = location.hostname || "127.0.0.1";
  var proto = location.protocol === "https:" ? "http:" : (location.protocol === "file:" ? "http:" : (location.protocol || "http:"));
  var override = "";
  try { override = new URLSearchParams(location.search).get("api") || ""; } catch (e) {}
  if (override && /^https?:\/\/[^/]+/.test(override)) {
    window.ARTIFACT_API = override.replace(/\/$/, "");
    window.ARTIFACT_API_SOURCE = "query";
  } else {
    window.ARTIFACT_API = proto + "//" + host + ":" + apiPort(location.protocol === "file:" ? "" : location.port);
    window.ARTIFACT_API_SOURCE = "same-host";
  }
  window.ARTIFACT_API_PORT_FOR = apiPort;
})();

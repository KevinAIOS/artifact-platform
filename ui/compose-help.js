// 输入框下的「可执行步骤」（2026-11-24）。全部类和业务页的输入框共用这一份，只在真需要时出现：
//   - 扫描说没有可派发的助手（GET /harnesses 的 defaultHarness 为空）：锁定那句之后，
//     列出服务端给的 installSteps（Claude Code／Codex／OpenCode CLI），写明是装在跑面板接口的那台机器上；
//   - 店里有用窗口灯的看板（brick=agent-board），且窗口状态没有上报（missing）或上报停了（stale／stopped）：
//     给跑 Grok Bot 那台电脑的安装／恢复命令。未接上窗口（not_attached）时保持安静，不出现接入／launch 文案。
// 不是横幅：不加回被否掉的窗口状态警示条，没有警示色块、没有常驻说明；平台从不替用户接窗口。
(function () {
  "use strict";

  var REPORTER_LABEL = "com.aios.artifact-status-reporter";
  var REPORTER_UNIT = "artifact-status-reporter";
  var REPORTER_KINDS = { missing: 1, stale: 1, stopped: 1 };

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function apiBase(explicit) {
    return String(explicit || window.ARTIFACT_API || "").replace(/\/$/, "");
  }

  // 跑面板接口的机器（派发在这里执行）：取 API 地址里的主机名。
  function apiHost(base) {
    var m = apiBase(base).match(/^https?:\/\/([^/:]+)/);
    return m ? m[1] : "跑面板接口的这台机器";
  }

  function line(name, cmd) {
    return '<div class="talk-step">' + (name ? '<span class="talk-step-name">' + esc(name) + "</span>" : "") +
      "<code>" + esc(cmd) + "</code></div>";
  }

  // 没有可派发的助手时的安装步骤；有默认助手或服务端没给步骤 → 空串。
  function installStepsHtml(scan, base) {
    if (!scan || scan.defaultHarness) return "";
    var steps = (scan.installSteps || []).filter(function (s) { return s && s.command; });
    if (!steps.length) return "";
    return '<p class="talk-steps-head">在 ' + esc(apiHost(base)) + " 上装其中一个，登录一次后刷新本页：</p>" +
      steps.map(function (s) { return line(s.name || s.id, s.command); }).join("");
  }

  function hasLampBoard(pages) {
    return (pages || []).some(function (p) { return p && p.brick === "agent-board"; });
  }

  function reporterHtml(status, pages, base) {
    if (!status || !hasLampBoard(pages)) return "";
    if (!REPORTER_KINDS[status.statusKind]) return "";
    var install = "python3 scripts/install-status-reporter.py --publish " + apiBase(base);
    if (status.statusKind === "missing") {
      return '<p class="talk-steps-head">窗口状态还没有上报到这个面板。在跑 Grok Bot 的那台电脑上运行一次（不会启动 Grok Bot）：</p>' +
        line("", install);
    }
    var host = status.statusOriginHost ? "（最后来自 " + esc(status.statusOriginHost) + "）" : "";
    return '<p class="talk-steps-head">窗口状态上报停了' + host + "。在那台电脑上重启上报，不行再重装：</p>" +
      line("macOS", "launchctl kickstart -k gui/$(id -u)/" + REPORTER_LABEL) +
      line("Linux", "systemctl --user restart " + REPORTER_UNIT) +
      line("重装", install);
  }

  function getJSON(base, path) {
    return fetch(apiBase(base) + path, { cache: "no-store" }).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.json();
    });
  }

  // 读 /pages 和 /grok-status（只读），给出上报的恢复步骤；任何一个读不到就不出。
  function fetchReporterHtml(base) {
    if (!apiBase(base)) return Promise.resolve("");
    return Promise.all([getJSON(base, "/pages"), getJSON(base, "/grok-status")]).then(function (r) {
      return reporterHtml(r[1], (r[0] && r[0].pages) || [], base);
    }).catch(function () { return ""; });
  }

  function paint(el, html) {
    if (!el) return;
    el.innerHTML = html || "";
    el.hidden = !html;
  }

  window.COMPOSE_HELP = {
    apiHost: apiHost,
    installStepsHtml: installStepsHtml,
    reporterHtml: reporterHtml,
    fetchReporterHtml: fetchReporterHtml,
    paint: paint,
  };
})();

// 合并层：优先打平台 API（8770），失败则用 sessionStorage + 假数据。
// 必须在 data.js 之后、app.js 之前加载。
(function () {
  const KEY = "artifact-ui-prototype-registry-v1";
  const API = (window.ARTIFACT_API || "http://127.0.0.1:8770").replace(/\/$/, "");
  const saved = Object.assign({ classes: [], signals: [], artifacts: [] },
    JSON.parse(sessionStorage.getItem(KEY) || "{}"));
  const save = () => sessionStorage.setItem(KEY, JSON.stringify(saved));

  window.DATA.classes.push(...saved.classes);
  window.DATA.signals.push(...saved.signals);
  window.DATA.platformArtifacts = saved.artifacts.slice();
  window.DATA.apiOnline = false;
  window.DATA.apiStore = null;

  function publicToLocal(a) {
    return {
      id: a.id,
      name: a.name,
      reference: a.reference,
      kind: a.kind || null,
      classes: a.classes || [],
      signals: a.signals || [],
      ontology: a.ontology || {},
      fromApi: true,
    };
  }

  async function api(path, opts) {
    const res = await fetch(API + path, Object.assign({
      headers: { "Content-Type": "application/json" },
    }, opts || {}));
    const data = await res.json().catch(() => ({}));
    if (!res.ok || data.ok === false) {
      throw new Error((data && data.error) || ("HTTP " + res.status));
    }
    return data;
  }

  window.REGISTRY = {
    apiBase: API,


    async refreshViews() {
      try {
        const data = await api("/views");
        window.DATA.apiOnline = true;
        window.DATA.views = data.views || [];
        return window.DATA.views;
      } catch (e) {
        window.DATA.views = window.DATA.views || [];
        return window.DATA.views;
      }
    },
    async refreshArtifacts() {
      try {
        const data = await api("/artifacts");
        window.DATA.apiOnline = true;
        window.DATA.apiStore = data.store || null;
        const list = (data.artifacts || []).map(publicToLocal);
        window.DATA.platformArtifacts = list;
        saved.artifacts = list;
        save();
        return list;
      } catch (e) {
        window.DATA.apiOnline = false;
        return window.DATA.platformArtifacts || [];
      }
    },

    async listClassesFromApi() {
      try {
        const data = await api("/classes");
        window.DATA.apiOnline = true;
        return data.classes || [];
      } catch (e) {
        return [];
      }
    },

    async refreshHarnesses(force) {
      try {
        let data;
        if (force) {
          try {
            data = await api("/harnesses/refresh", { method: "POST", body: "{}" });
          } catch (e1) {
            // fallback if POST route missing on older server
            data = await api("/harnesses?force=1&refresh=1");
          }
        } else {
          data = await api("/harnesses");
        }
        window.DATA.apiOnline = true;
        window.DATA.harnessError = null;
        window.DATA.harnesses = data;
        return data;
      } catch (e) {
        window.DATA.harnessError = (e && e.message) ? e.message : String(e);
        window.DATA.harnesses = window.DATA.harnesses || null;
        return null;
      }
    },

    // 新类没有实例和指标；若 API 在线，同时记一条「类定义」提示到本地（类仍来自假数据模型）。
    addClass({ name, desc, noun }) {
      const id = `u-c-${Date.now()}`;
      saved.classes.push({
        id, name, desc, noun, registered: true, owner: "类负责人",
        windowNote: "尚无实例，暂无统计窗口",
        talkHint: `列出这类下需要补录的${noun}`,
        metrics: [], instances: [],
      });
      save();
      // 非阻塞：把类名挂到一个占位虚 Artifact 上，便于面板类清单与 store 对齐
      this.ensureClassOnStore(name).catch(() => {});
      return id;
    },

    addSignal({ name, classIds, note, state }) {
      const id = `u-s-${Date.now()}`;
      const firstClass = window.DATA.classes.find((c) => c.id === classIds[0]);
      saved.signals.push({
        id, name, classIds, note, state, registered: true,
        owner: firstClass ? firstClass.owner : "类负责人",
        level: "未配置", window: "未配置",
        talkHint: "这个信号应该看哪些指标？",
        metrics: [],
      });
      save();
      return id;
    },

    async ensureClassOnStore(className) {
      if (!className) return null;
      try {
        // 用一个「类目录」虚对象聚合已注册类名（可选）；更常见是挂在真实 Artifact 上。
        // 这里仅探测 API；真正挂类发生在新建 Artifact 时。
        await api("/health");
        window.DATA.apiOnline = true;
        return true;
      } catch (e) {
        window.DATA.apiOnline = false;
        return false;
      }
    },

    async upsertArtifact({ name, reference, kind, className, signalName, targetHarnessId, targetHarnessName, utterance }) {
      if (!name) throw new Error("名称必填");
      // 目标 harness 本刀只记本地 note；下一刀经该 harness 派发 MCP／skill。
      if (targetHarnessId || targetHarnessName) {
        try {
          const notes = JSON.parse(sessionStorage.getItem("artifact-ui-harness-notes") || "[]");
          notes.unshift({
            at: new Date().toISOString(),
            name,
            utterance: utterance || null,
            targetHarnessId: targetHarnessId || null,
            targetHarnessName: targetHarnessName || null,
          });
          sessionStorage.setItem("artifact-ui-harness-notes", JSON.stringify(notes.slice(0, 50)));
        } catch (e) {}
      }
      // API path
      try {
        const up = await api("/artifacts/upsert", {
          method: "POST",
          body: JSON.stringify({ name, reference: reference || undefined, kind: kind || undefined }),
        });
        let art = up.artifact;
        if (className) {
          const att = await api("/artifacts/attach", {
            method: "POST",
            body: JSON.stringify({ reference: art.reference, key: "class", value: className }),
          });
          art = att.artifact;
        }
        if (signalName) {
          const att = await api("/artifacts/attach", {
            method: "POST",
            body: JSON.stringify({ reference: art.reference, key: "signal", value: signalName }),
          });
          art = att.artifact;
        }
        window.DATA.apiOnline = true;
        await this.refreshArtifacts();
        return publicToLocal(art);
      } catch (e) {
        // fallback local
        const local = {
          id: `u-a-${Date.now()}`,
          name,
          reference: reference || `art://local-${Date.now()}`,
          kind: kind || null,
          classes: className ? [className] : [],
          signals: signalName ? [signalName] : [],
          ontology: {},
          fromApi: false,
        };
        if (className) local.ontology.class = [className];
        if (signalName) local.ontology.signal = signalName;
        saved.artifacts.unshift(local);
        window.DATA.platformArtifacts = saved.artifacts.slice();
        save();
        return local;
      }
    },

    // context: { pageRef } when the sentence comes from a business page's box (page.html).
    async dispatchHarness(utterance, harnessId, context) {
      const body = { utterance: utterance };
      if (harnessId) body.harnessId = harnessId;
      if (context && context.pageRef) body.pageRef = String(context.pageRef);
      return api("/harnesses/dispatch", {
        method: "POST",
        body: JSON.stringify(body),
      });
    },

    async getHarnessJob(jobId) {
      return api("/harnesses/jobs/" + encodeURIComponent(jobId));
    },

    // Kept for old MCP / leftover callers. The panel top box must not use this.
    async createViewFromUtterance(utterance) {
      const res = await fetch(API + "/views/from-utterance", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ utterance: utterance }),
      });
      const data = await res.json().catch(() => ({}));
      if (data && data.matched === false) return data;
      if (data && data.matched && data.ok === false) return data;
      if (!res.ok || data.ok === false) {
        throw new Error((data && data.error) || ("HTTP " + res.status));
      }
      window.DATA.apiOnline = true;
      return data;
    },

    async attachOntology({ reference, name, id, key, value }) {
      try {
        const att = await api("/artifacts/attach", {
          method: "POST",
          body: JSON.stringify({ reference, name, id, key, value }),
        });
        await this.refreshArtifacts();
        return publicToLocal(att.artifact);
      } catch (e) {
        const list = window.DATA.platformArtifacts || [];
        const art = list.find((a) =>
          (reference && a.reference === reference) ||
          (id && a.id === id) ||
          (name && a.name === name));
        if (!art) throw e;
        art.ontology = art.ontology || {};
        if (key === "class") {
          art.classes = art.classes || [];
          if (!art.classes.includes(value)) art.classes.push(value);
          art.ontology.class = art.classes.slice();
        } else if (key === "signal") {
          art.signals = art.signals || [];
          if (!art.signals.includes(value)) art.signals.push(value);
          art.ontology.signal = value;
        } else {
          art.ontology[key] = value;
        }
        save();
        return art;
      }
    },
  };

  // kick off non-blocking refresh so index can re-render when ready
  window.DATA.harnesses = null;
  window.REGISTRY._ready = window.REGISTRY.refreshArtifacts();
  window.REGISTRY._harnessesReady = window.REGISTRY.refreshHarnesses(false);
})();

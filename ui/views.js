// View 积木渲染器：从 8770 /views 拉定义，按 parts 或 brick 挂卡片。
// 画布按定义摆零件，不写自由 x/y。依赖：registry.js（API）、可选 SortableJS。
(function () {
  const KNOWN = {
    canvas: true, table: true, board: true, gallery: true, timeline: true,
    parallel: true, trend: true, "signal-state": true, harness: true,
    tree: true, doc: true,
  };

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function apiBase() {
    try {
      return (window.REGISTRY && window.REGISTRY.apiBase) || "http://127.0.0.1:8770";
    } catch (e) {
      return "http://127.0.0.1:8770";
    }
  }

  async function fetchJson(url, opts) {
    const res = await fetch(url, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok || data.ok === false) throw new Error((data && data.error) || ("HTTP " + res.status));
    return data;
  }

  async function fetchViews() {
    const data = await fetchJson(apiBase() + "/views");
    return data.views || [];
  }

  function hasParts(view) {
    return Array.isArray(view && view.parts) && view.parts.length > 0;
  }

  // 平台类（GET /classes 的 items，来自店）→ card-slot 可读的字段
  function projectPlatformClasses(list) {
    return (list || []).map((c) => {
      if (typeof c === "string") c = { id: c, name: c };
      const count = Number(c.count != null ? c.count : (c.instances || []).length) || 0;
      const status = c.status || {};
      const doing = Number(status.doing || 0);
      const noun = c.noun || "实例";
      return {
        id: c.id || c.name,
        name: c.name,
        desc: c.desc || "",
        summary: c.summary || `${count} 个${noun}`,
        tasks: c.tasks || `${doing} 个进行中`,
        class: c.name,
        kind: noun,
        reference: c.reference || c.id || c.name,
        instances: c.instances || [],
      };
    });
  }

  // 空 Artifact 绑定：没有 class，也没有非空 refs（bind={} 或 refs=[]）
  function isEmptyArtifactBind(bind) {
    bind = bind || {};
    if (bind.source === "classes") return false;
    if (bind.class) return false;
    return !(Array.isArray(bind.refs) && bind.refs.length);
  }

  function bindItems(view) {
    const bind = (view && view.bind) || {};
    const source = bind.source || "artifacts";
    if (source === "classes") {
      // 从店里读平台类（mountViews 拉 GET /classes），不读原型硬编码 DATA.classes
      return projectPlatformClasses((window.DATA && window.DATA.platformClasses) || []);
    }
    let list = ((window.DATA && window.DATA.platformArtifacts) || []).slice();
    if (bind.class) {
      const cn = String(bind.class);
      list = list.filter((a) => (a.classes || []).includes(cn));
    }
    if (Array.isArray(bind.refs) && bind.refs.length) {
      const refs = new Set(bind.refs.map(String));
      list = list.filter((a) => refs.has(String(a.reference || "")) || refs.has(String(a.id || "")) || refs.has(String(a.name || "")));
    }
    return list;
  }

  function seriesRefsOf(view) {
    const bind = (view && view.bind) || {};
    const refs = bind.seriesRefs || bind.series || [];
    return Array.isArray(refs) ? refs.map(String).filter(Boolean) : [];
  }

  function boundSeries(view) {
    const refs = seriesRefsOf(view);
    const all = (window.DATA && window.DATA.series) || [];
    if (!refs.length) return [];
    return refs.map((r) => all.find((s) => String(s.reference) === r || String(s.id) === r)).filter(Boolean);
  }

  const ACCENTS = {
    violet: "#bf5af2", purple: "#bf5af2", blue: "#0a84ff",
    green: "#30d158", orange: "#ff9f0a", red: "#ff453a",
    cyan: "#64d2ff", yellow: "#ffd60a", pink: "#ff375f",
  };

  function accentOf(view) {
    const raw = String(((view && view.theme) || {}).accent || "").trim();
    if (!raw) return "";
    if (raw.charAt(0) === "#") return raw;
    return ACCENTS[raw.toLowerCase()] || raw;
  }

  // theme.surface：按 View 换纸面预设（dark 黑 / light 白 / ivory 米白）；无法识别返回 ""，保持默认暗色
  const SURFACES = {
    dark: "dark", black: "dark", "黑": "dark", "黑色": "dark", "黑底": "dark",
    light: "light", white: "light", "白": "light", "白色": "light", "白底": "light",
    ivory: "ivory", cream: "ivory", offwhite: "ivory", "off-white": "ivory", "off white": "ivory", "米白": "ivory", "米白色": "ivory",
  };

  function surfaceOf(view) {
    const raw = String(((view && view.theme) || {}).surface || "").trim().toLowerCase();
    if (!raw) return "";
    return SURFACES[raw] || "";
  }

  function surfaceAttr(view) {
    const s = surfaceOf(view);
    // dark 即默认外观，不额外挂属性
    return s && s !== "dark" ? ` data-surface="${s}"` : "";
  }

  function syncSurface(section, view) {
    if (!section || !section.setAttribute) return;
    const s = surfaceOf(view);
    if (s && s !== "dark") section.setAttribute("data-surface", s);
    else section.removeAttribute("data-surface");
  }

  function findPartOfTypes(parts, types) {
    const want = {};
    (types || []).forEach((t) => { want[t] = true; });
    const queue = (parts || []).slice();
    while (queue.length) {
      const part = queue.shift();
      if (!part || typeof part !== "object") continue;
      if (want[part.type]) return part;
      if (Array.isArray(part.parts)) queue.push.apply(queue, part.parts);
      if (Array.isArray(part.children)) queue.push.apply(queue, part.children);
    }
    return null;
  }

  function collectPartsOfType(parts, type) {
    const out = [];
    const queue = (parts || []).slice();
    while (queue.length) {
      const part = queue.shift();
      if (!part || typeof part !== "object") continue;
      if (part.type === type) out.push(part);
      if (Array.isArray(part.parts)) queue.push.apply(queue, part.parts);
      if (Array.isArray(part.children)) queue.push.apply(queue, part.children);
    }
    return out;
  }

  function cardShell(view, bodyHtml) {
    const brick = view.brick || "?";
    const ref = view.reference || "";
    return `<section class="card view-brick" data-brick="${esc(brick)}" data-ref="${esc(ref)}"${surfaceAttr(view)}>
      <div class="card-head">
        <div>
          <h2>${esc(view.name || view.title || "未命名 View")}</h2>
          <span class="muted small">积木 ${esc(brick)}${ref ? " · " + esc(ref) : ""}</span>
        </div>
      </div>
      <div class="view-brick-body">${bodyHtml}${declaredOn(view) ? renderViewDocks(view) : ""}</div>
    </section>`;
  }

  function renderUnsupported(view) {
    return cardShell(view, `<p class="muted empty">未支持积木「${esc(view.brick)}」</p>`);
  }

  function fieldValue(item, path) {
    if (path == null || path === "") return "";
    if (typeof path !== "string") return "";
    let cur = item;
    path.split(".").forEach((key) => {
      if (cur == null) return;
      cur = cur[key];
    });
    if (cur == null) return "";
    if (Array.isArray(cur)) return cur.join("、");
    if (typeof cur === "object") return "";
    return String(cur);
  }

  function actionHref(action, item) {
    if (!action || typeof action !== "object") return "";
    let href = String(action.href || "");
    const id = encodeURIComponent(item.id || "");
    const ref = encodeURIComponent(item.reference || item.id || "");
    href = href.replace(/\{id\}/g, id).replace(/\{reference\}/g, ref);
    return href;
  }

  // 画布格子类零件：每个 part 按自己的 type 独立出格子，互不丢弃。
  const GRID_PART_TYPES = { "card-slot": true, "series-card": true, "text-card": true };
  // 整块零件：独占一张 View（树／文档／表／序列引用），保持原路径。
  const BLOCK_PART_TYPES = { tree: true, "doc-block": true, doc: true, series: true, table: true };

  function flattenCanvasParts(parts) {
    const out = [];
    (parts || []).forEach((p) => {
      if (!p || typeof p !== "object") { out.push(p); return; }
      if (p.type === "canvas") {
        const kids = Array.isArray(p.parts) ? p.parts : (Array.isArray(p.children) ? p.children : []);
        out.push.apply(out, flattenCanvasParts(kids));
        return;
      }
      out.push(p);
    });
    return out;
  }

  function renderFromParts(view, items) {
    const flat = flattenCanvasParts(view.parts);
    const hasGrid = flat.some((p) => p && GRID_PART_TYPES[p.type]);
    const hasBlock = flat.some((p) => p && BLOCK_PART_TYPES[p.type]);
    if (!hasGrid && hasBlock) {
      // 只有整块零件（树／文档／表／序列引用）：沿用整块渲染
      const part = findPartOfTypes(view.parts, ["tree", "doc-block", "doc", "series", "table"]);
      if (part.type === "tree") return renderTree(view, items, part);
      if (part.type === "doc-block" || part.type === "doc") return renderDoc(view, part);
      if (part.type === "series") {
        return (view.brick === "table") ? renderSeriesTable(view) : renderSeriesTrend(view);
      }
      return seriesRefsOf(view).length ? renderSeriesTable(view) : renderTable(view, items);
    }
    return renderCanvasGrid(view, items, flat);
  }

  function canvasSelectCtx(view) {
    const interaction = view.interaction || {};
    return {
      canSelect: interaction.select === "multi" || interaction.select === "single",
      selected: new Set(((view.state || {}).selection || []).map(String)),
    };
  }

  function checkBox(isSel) {
    return `<label class="view-card-check" title="选中"><input type="checkbox" ${isSel ? "checked" : ""}></label>`;
  }

  function renderUnsupportedCell(part) {
    const t = part && typeof part === "object" ? part.type : "";
    return `<article class="entry unknown-part part-placeholder" data-type="${esc(t || "")}" data-part-type="${esc(t || "")}">
        <div class="unsupported-part-label">未支持零件</div>
        ${t ? `<div class="muted small">${esc(t)}</div>` : ""}
      </article>`;
  }

  function textCardContent(part) {
    const slots = (part && typeof part.slots === "object" && part.slots) || {};
    const textObj = (part && typeof part.text === "object" && part.text) || {};
    const pick = function () {
      for (let i = 0; i < arguments.length; i++) {
        const v = arguments[i];
        if (v != null && typeof v !== "object" && String(v).trim() !== "") return String(v);
      }
      return "";
    };
    return {
      title: pick(part.title, slots.title, textObj.title, part.name),
      body: pick(part.body, slots.body, textObj.body, typeof part.text === "string" ? part.text : "", part.content),
    };
  }


  function declaredOn(view) {
    const d = view && view.interaction && view.interaction.declared;
    return String(d || "").toLowerCase() === "on";
  }

  const DECL_EDIT_FIELDS = {
    "text-card": { title: true, body: true },
    "doc-block": { text: true, "items[].text": true },
    doc: { text: true, "items[].text": true },
    "series-card": { title: true },
    tree: { "items[].text": true, name: true },
  };

  const DECL_OPS = {
    "remove-part": true, "remove-block": true, "append-item": true, "remove-item": true,
    "append-block": true, "append-part": true, "append": true,
    "apply-mark": true, "reorder": true, "set": true,
    "call-mcp": true, "dispatch": true
  };
  const DECL_MARKS = { color: true, background: true, bold: true, italic: true, underline: true, strike: true, link: true, size: true };
  const BOOL_MARKS = { bold: true, italic: true, underline: true, strike: true };
  const SET_PATHS = {
    "theme.accent": true,
    "theme.surface": true,
    "theme.titleColor": true,
    "layout.columns": true,
    "layout.gap": true
  };
  const MCP_HTTP = {
    upsert_view: "/views/upsert",
    upsert_theme: "/theme/upsert",
    update_view_state: "/views/state"
  };
  const DECL_SHOWS = { hover: true, always: true, toolbar: true, sticky: true, "on-select": true };

  function normalizeColor(v) {
    const s = String(v == null ? "" : v).trim();
    const m3 = s.match(/^#([0-9a-fA-F]{3})$/);
    if (m3) {
      const a = m3[1];
      return ("#" + a[0] + a[0] + a[1] + a[1] + a[2] + a[2]).toLowerCase();
    }
    if (/^#[0-9a-fA-F]{6}$/.test(s)) return s.toLowerCase();
    return "";
  }

  function inkOnColor(color) {
    const c = normalizeColor(color).slice(1);
    if (c.length !== 6) return "#fff";
    const r = parseInt(c.slice(0, 2), 16);
    const g = parseInt(c.slice(2, 4), 16);
    const b = parseInt(c.slice(4, 6), 16);
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255 > 0.65 ? "#111111" : "#ffffff";
  }

  function sanitizeLink(v) {
    const s = String(v == null ? "" : v).trim();
    if (!s || /^(javascript|data|vbscript):/i.test(s)) return "";
    if (/^(https?:\/\/|\/|#)/i.test(s)) return s;
    return "";
  }

  function sanitizeSize(v) {
    const s = String(v == null ? "" : v).trim();
    if (/^(xx-small|x-small|small|medium|large|x-large|xx-large)$/.test(s)) return s;
    if (/^\d+(\.\d+)?(px|em|rem)$/.test(s)) return s;
    if (/^\d+$/.test(s)) {
      const n = Number(s);
      if (n >= 8 && n <= 72) return n + "px";
    }
    return "";
  }

  function markOn(v) {
    return !(v === false || v === 0 || v === "false" || v === "0" || v === "off" || v === "no");
  }

  function sanitizeMarks(raw) {
    const out = {};
    if (!raw || typeof raw !== "object") return out;
    const c = normalizeColor(raw.color);
    if (c) out.color = c;
    const bg = normalizeColor(raw.background);
    if (bg) out.background = bg;
    Object.keys(BOOL_MARKS).forEach((k) => { if (raw[k]) out[k] = true; });
    const link = sanitizeLink(raw.link);
    if (link) out.link = link;
    const size = sanitizeSize(raw.size);
    if (size) out.size = size;
    return out;
  }

  function marksKey(m) {
    const s = sanitizeMarks(m);
    return ["color", "background", "bold", "italic", "underline", "strike", "link", "size"]
      .filter((k) => s[k]).map((k) => k + ":" + s[k]).join("|");
  }

  function setMarkValue(marks, mark, value) {
    if (mark === "color") {
      const c = normalizeColor(value);
      if (c) marks.color = c; else delete marks.color;
    } else if (mark === "background") {
      const c = normalizeColor(value);
      if (c) marks.background = c; else delete marks.background;
    } else if (BOOL_MARKS[mark]) {
      if (markOn(value)) marks[mark] = true; else delete marks[mark];
    } else if (mark === "link") {
      const l = sanitizeLink(value);
      if (l) marks.link = l; else delete marks.link;
    } else if (mark === "size") {
      const s = sanitizeSize(value);
      if (s) marks.size = s; else delete marks.size;
    }
    return marks;
  }

  function markIsValid(mark, value) {
    if (!DECL_MARKS[mark]) return false;
    if (mark === "color" || mark === "background") return !!normalizeColor(value);
    if (mark === "link") return !!sanitizeLink(value);
    if (mark === "size") return !!sanitizeSize(value);
    return !!BOOL_MARKS[mark];
  }

  function compactRuns(runs) {
    const out = [];
    (runs || []).forEach((r) => {
      const text = String((r && r.text) || "");
      if (!text) return;
      const marks = sanitizeMarks(r && r.marks);
      const last = out[out.length - 1];
      if (last && marksKey(last.marks) === marksKey(marks)) last.text += text;
      else out.push({ text: text, marks: marks });
    });
    return out;
  }

  function plainFromRuns(runs) {
    return compactRuns(runs).map((r) => r.text).join("");
  }

  function runsFromPlain(text) {
    const s = String(text == null ? "" : text);
    return s ? [{ text: s, marks: {} }] : [];
  }

  function runsHaveMarks(runs) {
    return compactRuns(runs).some((r) => marksKey(r.marks));
  }

  function readField(host, field) {
    if (field === "title") return { text: String((host && host.title) || ""), runs: (host && host.titleRuns) || null };
    if (field === "body") return { text: String((host && host.body) || ""), runs: (host && host.bodyRuns) || null };
    if (field === "text") return { text: String((host && host.text) || ""), runs: (host && host.runs) || null };
    return { text: "", runs: null };
  }

  function writeField(host, field, text, runs) {
    const compact = compactRuns(runs);
    const plain = plainFromRuns(compact);
    const finalText = text != null ? String(text) : plain;
    const keep = runsHaveMarks(compact) && plain === finalText;
    if (field === "title") {
      host.title = finalText;
      if (keep) host.titleRuns = compact;
      else delete host.titleRuns;
      return;
    }
    if (field === "body") {
      host.body = finalText;
      if (keep) host.bodyRuns = compact;
      else delete host.bodyRuns;
      return;
    }
    if (field === "text") {
      host.text = finalText;
      if (keep) host.runs = compact;
      else delete host.runs;
    }
  }

  function writeItemText(block, idx, text, runs) {
    const compact = compactRuns(runs);
    const plain = plainFromRuns(compact);
    const finalText = text != null ? String(text) : plain;
    const keep = runsHaveMarks(compact) && plain === finalText;
    const cur = block.items[idx];
    if (cur && typeof cur === "object") {
      cur.text = finalText;
      if (keep) cur.runs = compact;
      else delete cur.runs;
    } else if (keep) {
      block.items[idx] = { text: finalText, runs: compact };
    } else {
      block.items[idx] = finalText;
    }
  }

  function itemRunsOf(it) {
    if (it && typeof it === "object") return it.runs || null;
    return null;
  }

  function renderRunsHtml(runs, fallbackText) {
    const list = compactRuns(runs && runs.length ? runs : runsFromPlain(fallbackText || ""));
    if (!list.length) return "";
    return list.map((r) => {
      const inner = esc(r.text);
      const m = r.marks || {};
      const attrs = [];
      const styles = [];
      if (m.color) { attrs.push("data-mark-color=\"" + esc(m.color) + "\""); styles.push("color:" + esc(m.color)); }
      if (m.background) { attrs.push("data-mark-bg=\"" + esc(m.background) + "\""); styles.push("background:" + esc(m.background)); }
      if (m.bold) { attrs.push("data-mark-bold=\"1\""); styles.push("font-weight:700"); }
      if (m.italic) { attrs.push("data-mark-italic=\"1\""); styles.push("font-style:italic"); }
      if (m.underline) { attrs.push("data-mark-underline=\"1\""); }
      if (m.strike) { attrs.push("data-mark-strike=\"1\""); }
      if (m.underline && m.strike) styles.push("text-decoration:underline line-through");
      else if (m.underline) styles.push("text-decoration:underline");
      else if (m.strike) styles.push("text-decoration:line-through");
      if (m.link) { attrs.push("data-mark-link=\"" + esc(m.link) + "\""); if (!m.underline && !m.strike) styles.push("text-decoration:underline"); }
      if (m.size) { attrs.push("data-mark-size=\"" + esc(m.size) + "\""); styles.push("font-size:" + esc(m.size)); }
      if (!attrs.length) return inner;
      return "<span class=\"decl-mark\" " + attrs.join(" ") + (styles.length ? " style=\"" + styles.join(";") + "\"" : "") + ">" + inner + "</span>";
    }).join("");
  }

  function rgbToHex(c) {
    const m = String(c || "").match(/^rgba?\((\d+),\s*(\d+),\s*(\d+)/i);
    if (!m) return normalizeColor(c);
    const h = (n) => Number(n).toString(16).padStart(2, "0");
    return normalizeColor("#" + h(m[1]) + h(m[2]) + h(m[3]));
  }

  function runsFromEditable(el) {
    const runs = [];
    const walk = (node, inherited) => {
      if (!node) return;
      if (node.nodeType === 3) {
        const text = String(node.nodeValue || "").replace(/\u00a0/g, " ");
        if (text) runs.push({ text: text, marks: sanitizeMarks(inherited) });
        return;
      }
      if (node.nodeType !== 1) return;
      if (node.tagName === "BR") {
        runs.push({ text: "\n", marks: {} });
        return;
      }
      const marks = Object.assign({}, inherited || {});
      const declared = node.getAttribute && node.getAttribute("data-mark-color");
      const fromStyle = node.style && node.style.color ? rgbToHex(node.style.color) : "";
      const color = normalizeColor(declared) || fromStyle;
      if (color) marks.color = color;
      const bgDecl = node.getAttribute && node.getAttribute("data-mark-bg");
      const fromBg = node.style && node.style.backgroundColor ? rgbToHex(node.style.backgroundColor) : "";
      const bg = normalizeColor(bgDecl) || fromBg;
      if (bg) marks.background = bg;
      if ((node.getAttribute && node.getAttribute("data-mark-bold")) || (node.style && /bold|700|800|900/.test(node.style.fontWeight))) marks.bold = true;
      if ((node.getAttribute && node.getAttribute("data-mark-italic")) || (node.style && node.style.fontStyle === "italic") || (node.tagName === "EM" || node.tagName === "I")) marks.italic = true;
      const deco = ((node.style && node.style.textDecoration) || "") + " " + ((node.style && node.style.textDecorationLine) || "");
      if ((node.getAttribute && node.getAttribute("data-mark-underline")) || /underline/.test(deco) || node.tagName === "U") marks.underline = true;
      if ((node.getAttribute && node.getAttribute("data-mark-strike")) || /line-through/.test(deco) || node.tagName === "S" || node.tagName === "STRIKE") marks.strike = true;
      const link = (node.getAttribute && (node.getAttribute("data-mark-link") || (node.tagName === "A" && node.getAttribute("href")))) || "";
      if (sanitizeLink(link)) marks.link = sanitizeLink(link);
      const sizeDecl = node.getAttribute && node.getAttribute("data-mark-size");
      const size = sanitizeSize(sizeDecl) || sanitizeSize(node.style && node.style.fontSize);
      if (size) marks.size = size;
      const kids = node.childNodes;
      if (!kids || !kids.length) {
        const t = String(node.textContent || "").replace(/\u00a0/g, " ");
        if (t) runs.push({ text: t, marks: marks });
        return;
      }
      for (let i = 0; i < kids.length; i++) walk(kids[i], marks);
    };
    walk(el, {});
    return compactRuns(runs);
  }

  function applyMarkToRuns(runs, start, end, mark, value) {
    const src = compactRuns(runs && runs.length ? runs : []);
    const plain = plainFromRuns(src);
    let a0 = Math.max(0, start | 0);
    let b0 = Math.min(plain.length, end | 0);
    if (b0 <= a0) return src;
    const pieces = [];
    let off = 0;
    src.forEach((r) => {
      const t = r.text;
      const a = off;
      const b = off + t.length;
      off = b;
      const segs = [[a, Math.min(b, a0)], [Math.max(a, a0), Math.min(b, b0)], [Math.max(a, b0), b]];
      segs.forEach((seg, i) => {
        const x = seg[0];
        const y = seg[1];
        if (y <= x) return;
        const slice = t.slice(x - a, y - a);
        const marks = Object.assign({}, r.marks || {});
        if (i === 1) setMarkValue(marks, mark, value);
        pieces.push({ text: slice, marks: marks });
      });
    });
    return compactRuns(pieces);
  }

  function offsetsInEditable(el) {
    const sel = window.getSelection && window.getSelection();
    if (!el || !sel || sel.rangeCount === 0) return null;
    const range = sel.getRangeAt(0);
    const root = range.commonAncestorContainer;
    if (!(el === root || el.contains(root))) return null;
    const pre = range.cloneRange();
    pre.selectNodeContents(el);
    pre.setEnd(range.startContainer, range.startOffset);
    const start = pre.toString().length;
    const end = start + range.toString().length;
    if (end <= start) return null;
    return { start: start, end: end };
  }

  function actionParams(a) {
    if (a && a.params && typeof a.params === "object") return a.params;
    // DECLARED_INTERACTION.md 第一期动作的参数字段名是 args（如 append-item 的 args.text）。
    return a && a.args && typeof a.args === "object" ? a.args : {};
  }

  function showOf(a) {
    const s = a && a.show;
    return DECL_SHOWS[s] ? s : "hover";
  }

  function isRenderableAction(a) {
    if (!a || !a.id || !a.label || !DECL_OPS[a.op]) return false;
    const p = actionParams(a);
    if (a.op === "apply-mark") return markIsValid(p.mark, p.value);
    if (a.op === "set") return !!SET_PATHS[String(p.path || "")];
    if (a.op === "call-mcp") return !!MCP_HTTP[String(p.tool || "")];
    if (a.op === "dispatch") return !!(p.utterance || p.text);
    return true;
  }

  function inlineActions(list) {
    return (list || []).filter((a) => {
      const s = showOf(a);
      return s === "hover" || s === "always" || s === "toolbar";
    });
  }

  function dockActions(list, kind) {
    return (list || []).filter((a) => showOf(a) === kind);
  }

  function mergeActions(lists) {
    const out = [];
    const seen = {};
    (lists || []).forEach((list) => {
      (list || []).forEach((a) => {
        if (!a || seen[String(a.id)]) return;
        seen[String(a.id)] = true;
        out.push(a);
      });
    });
    return out;
  }

  function renderDeclActionButtons(actions) {
    return (actions || []).map((a) => {
      const show = showOf(a);
      const confirm = a.confirm != null && String(a.confirm) !== "" ? String(a.confirm) : "";
      const params = actionParams(a);
      const color = a.op === "apply-mark" && (params.mark === "color" || params.mark === "background") ? normalizeColor(params.value) : "";
      const req = a.requires != null && String(a.requires) !== "" ? String(a.requires) : "";
      const paramAttr = Object.keys(params).length ? ` data-decl-params="${esc(JSON.stringify(params))}"` : "";
      const colorAttr = color ? ` data-mark="color" data-decl-color="${esc(color)}" class="decl-action is-color"` : ` class="decl-action"`;
      const ink = color ? inkOnColor(color) : "";
      const styleAttr = color ? ` style="--decl-color:${esc(color)};background:${esc(color)};color:${esc(ink)}"` : "";
      return `<button type="button"${colorAttr} data-decl-op="${esc(a.op)}" data-decl-action="${esc(String(a.id))}" data-show="${esc(show)}"${req ? ` data-requires="${esc(req)}"` : ""}${confirm ? ` data-confirm="${esc(confirm)}"` : ""}${paramAttr}${styleAttr}>${esc(String(a.label))}</button>`;
    }).join("");
  }


  function editSpec(host) {
    const e = host && host.edit;
    if (!e || typeof e !== "object") return null;
    const fields = Array.isArray(e.fields) ? e.fields.map(String) : [];
    return {
      fields: fields,
      commit: e.commit === "enter" ? "enter" : "blur",
      multiline: !!e.multiline,
      maxLength: e.maxLength != null && isFinite(Number(e.maxLength)) ? Number(e.maxLength) : null,
    };
  }

  function canEditField(partType, host, field, owner) {
    const allow = DECL_EDIT_FIELDS[partType] || DECL_EDIT_FIELDS["doc-block"];
    if (!allow || !allow[field]) return false;
    const spec = editSpec(host) || editSpec(owner);
    return !!(spec && spec.fields.indexOf(field) >= 0);
  }

  function docEditTemplate(part) {
    if (!part) return null;
    const own = part.edit && typeof part.edit === "object" ? part.edit : null;
    if (own) return JSON.parse(JSON.stringify(own));
    const blocks = part.blocks || [];
    for (let i = 0; i < blocks.length; i++) {
      const e = blocks[i] && blocks[i].edit;
      if (e && typeof e === "object") return JSON.parse(JSON.stringify(e));
    }
    return null;
  }

  function preserveDocEdit(part, removed) {
    if (!part || (part.edit && typeof part.edit === "object")) return;
    const from = (removed && removed.edit) || docEditTemplate(part);
    if (from) part.edit = JSON.parse(JSON.stringify(from));
  }

  function actionsOf(host) {
    const list = host && Array.isArray(host.actions) ? host.actions : [];
    return list.filter(isRenderableAction);
  }

  function renderDeclActions(actions) {
    if (!actions || !actions.length) return "";
    const always = actions.some((a) => showOf(a) === "always" || showOf(a) === "toolbar");
    return `<div class="decl-actions${always ? " is-always" : ""}">${renderDeclActionButtons(actions)}</div>`;
  }

  function renderDeclDock(actions, kind) {
    if (!actions || !actions.length) return "";
    const cls = kind === "on-select" ? "decl-select-bar" : "decl-sticky-bar";
    return `<div class="decl-dock ${cls}" data-dock="${esc(kind)}">${renderDeclActionButtons(actions)}</div>`;
  }

  function renderViewDocks(view) {
    const acts = actionsOf((view && view.interaction) || {});
    if (!acts.length) return "";
    const sticky = dockActions(acts, "sticky").concat(inlineActions(acts));
    return renderDeclDock(sticky, "sticky") + renderDeclDock(dockActions(acts, "on-select"), "on-select");
  }

  function itemTextOf(it) {
    if (it && typeof it === "object") return String(it.text != null ? it.text : "");
    return String(it == null ? "" : it);
  }

  function editAttrs(spec, field) {
    if (!spec) return "";
    return ` contenteditable="true" spellcheck="false" data-decl-edit="${esc(field)}" data-commit="${esc(spec.commit)}"${spec.multiline ? ' data-multiline="1"' : ""}${spec.maxLength != null ? ` data-max="${spec.maxLength}"` : ""}`;
  }

  function renderTextCardCell(part, ctx, idx, view) {
    const c = textCardContent(part || {});
    const key = String((part && part.id) || "");
    const selectable = ctx.canSelect && !!key;
    const isSel = selectable && ctx.selected.has(key);
    const decl = declaredOn(view) && !!key;
    const spec = decl ? editSpec(part) : null;
    const titleEdit = decl && canEditField("text-card", part, "title");
    const bodyEdit = decl && canEditField("text-card", part, "body");
    const allActs = decl ? actionsOf(part) : [];
    const acts = inlineActions(allActs);
    const stickyActs = dockActions(allActs, "sticky");
    const selectActs = dockActions(allActs, "on-select");
    const cls = ["entry", "view-card", "text-card", selectable ? "has-check" : "", isSel ? "is-selected" : "", (titleEdit || bodyEdit || allActs.length) ? "is-declared" : ""]
      .filter(Boolean).join(" ");
    const titleRuns = (part && part.titleRuns) || null;
    const bodyRuns = (part && part.bodyRuns) || null;
    const titleInner = renderRunsHtml(titleRuns, c.title || "");
    const bodyInner = renderRunsHtml(bodyRuns, c.body || "");
    const titleHtml = titleEdit
      ? `<div class="entry-name text-card-title decl-editable" title="${esc(c.title || "")}"${editAttrs(spec, "title")}>${titleInner}</div>`
      : `<div class="entry-name text-card-title" title="${esc(c.title || "")}">${titleInner}</div>`;
    const bodyHtml = (c.body || bodyEdit || (bodyRuns && bodyRuns.length))
      ? (bodyEdit
        ? `<p class="entry-text text-card-body decl-editable" title="${esc(c.body || "")}"${editAttrs(spec, "body")}>${bodyInner}</p>`
        : `<p class="entry-text text-card-body" title="${esc(c.body)}">${bodyInner}</p>`)
      : "";
    return `<article class="${cls}"${key ? ` data-id="${esc(key)}" data-part-id="${esc(key)}"` : ""} data-part-type="text-card" tabindex="0">
        ${selectable ? checkBox(isSel) : ""}
        ${titleHtml}
        ${bodyHtml}
        ${renderDeclActions(acts)}
        ${renderDeclDock(stickyActs, "sticky")}
        ${renderDeclDock(selectActs, "on-select")}
      </article>`;
  }

  function cardSlotPartRef(part) {
    const r = part && (part.ref || part.reference || part.itemRef || part.artifact || part.item);
    return r == null || typeof r === "object" ? "" : String(r);
  }

  function findItemByRef(items, ref) {
    return items.find((x) => String(x.reference || "") === ref || String(x.id || "") === ref || String(x.name || "") === ref) || null;
  }

  function renderCardSlotCell(item, part, ctx, view) {
    const slots = part.slots || {};
    const compact = !slots.body && !slots.status;
    const key = String(item.id || item.reference || item.name || "");
    const href = actionHref(slots.action, item);
    const kicker = slots.kicker ? fieldValue(item, slots.kicker) : "";
    const title = slots.title ? fieldValue(item, slots.title) : "";
    const body = slots.body ? fieldValue(item, slots.body) : "";
    const status = slots.status ? fieldValue(item, slots.status) : "";
    const isSel = ctx.selected.has(key);
    const partId = part && part.id != null && String(part.id) !== "" ? String(part.id) : "";
    const live = !!(view && declaredOn(view) && partId);
    const acts = live ? actionsOf(part) : [];
    const cls = [
      "entry", "view-card",
      compact ? "is-compact" : "",
      ctx.canSelect ? "has-check" : "",
      isSel ? "is-selected" : "",
      (live && acts.length) ? "is-declared" : "",
    ].filter(Boolean).join(" ");
    const idAttr = partId ? ` data-part-id="${esc(partId)}"` : "";
    return `<article class="${cls}" data-id="${esc(key)}" data-href="${esc(href)}" data-part-type="card-slot"${idAttr} tabindex="0">
        ${ctx.canSelect ? checkBox(isSel) : ""}
        ${kicker ? `<div class="entry-kind">${esc(kicker)}</div>` : ""}
        ${title ? `<div class="entry-name">${esc(title)}</div>` : ""}
        ${body ? `<p class="entry-text">${esc(body)}</p>` : ""}
        ${status ? `<div class="entry-foot"><span class="entry-tasks">${esc(status)}</span></div>` : ""}
        ${renderDeclActions(inlineActions(acts))}
        ${renderDeclDock(dockActions(acts, "sticky"), "sticky")}
      </article>`;
  }
  function renderEmptySlotCell(part) {
    return `<article class="entry view-card is-empty-slot" data-part-type="card-slot">
        <div class="muted small">暂无对象</div>
      </article>`;
  }

  function renderCanvasGrid(view, items, flat) {
    const layout = view.layout || {};
    const cols = Math.max(1, Number(layout.columns) || 1);
    const gap = layout.gap != null && layout.gap !== "" ? Number(layout.gap) : 16;
    const ctx = canvasSelectCtx(view);
    const seriesParts = flat.filter((p) => p && p.type === "series-card");
    const perPart = seriesParts.some((p) => p.seriesRef || p.series);
    let expandedBound = false;
    const slotParts = flat.filter((p) => p && p.type === "card-slot");
    const slotTemplate = slotParts.length === 1 && !cardSlotPartRef(slotParts[0]);
    let slotCursor = 0;
    const cells = [];
    flat.forEach((part, idx) => {
      const type = part && typeof part === "object" ? part.type : "";
      if (type === "card-slot") {
        const ref = cardSlotPartRef(part);
        if (ref) {
          // 零件自己指了对象：只出这一格
          const item = findItemByRef(items, ref);
          cells.push(item ? renderCardSlotCell(item, part, ctx, view) : renderEmptySlotCell(part));
        } else if (slotTemplate) {
          // 只有一个 card-slot：当模板，绑定的每个对象一格（类业务卡等旧定义）
          if (items.length) items.forEach((item) => cells.push(renderCardSlotCell(item, part, ctx, view)));
          else cells.push(`<p class="muted empty view-cell-empty">暂无对象</p>`);
        } else {
          // 多个 card-slot：每个零件一格，按顺序取第 N 个对象
          const item = items[slotCursor++];
          cells.push(item ? renderCardSlotCell(item, part, ctx, view) : renderEmptySlotCell(part));
        }
      } else if (type === "series-card") {
        if (part.seriesRef || part.series) {
          const s = resolveBoundSeries(part.seriesRef || part.series);
          cells.push(s ? renderOneSeriesCard(s, part, ctx, view) : renderMissingSeriesCell(part));
        } else if (!perPart && !expandedBound) {
          expandedBound = true;
          const list = boundSeries(view);
          if (list.length) list.forEach((s) => cells.push(renderOneSeriesCard(s, part, ctx, view)));
          else cells.push(`<p class="muted empty view-cell-empty">未绑定序列</p>`);
        }
      } else if (type === "text-card") {
        cells.push(renderTextCardCell(part, ctx, idx, view));
      } else if (type === "series") {
        // 仅是序列引用，本身不渲染格子
      } else {
        cells.push(renderUnsupportedCell(part));
      }
    });
    const html = cells.join("") || `<p class="muted empty">画布还没有零件</p>`;
    const style = `--view-cols:${cols};--view-gap:${gap}px`;
    const hasSeries = seriesParts.length ? " series-card-grid" : "";
    return cardShell(view, `<div class="view-card-grid${hasSeries}" style="${style}">${html}</div>`);
  }

  function renderMissingSeriesCell(part) {
    return `<article class="entry view-card series-card is-missing" data-part-type="series-card">
        <div class="entry-name series-card-title">${esc(part.seriesRef || part.series || "序列")}</div>
        <div class="series-card-spark is-empty muted">店里没有这条序列</div>
        <div class="entry-foot series-card-value">—</div>
      </article>`;
  }

  function latestSeriesPoint(series) {
    const pts = ((series && series.points) || []).slice().sort((a, b) => String(a.t).localeCompare(String(b.t)));
    for (let i = pts.length - 1; i >= 0; i--) {
      const v = Number(pts[i] && pts[i].v);
      if (!isNaN(v)) return { t: pts[i].t, v: v };
    }
    return null;
  }

  function renderSparkline(series) {
    const pts = ((series && series.points) || []).slice()
      .sort((a, b) => String(a.t).localeCompare(String(b.t)))
      .filter((pt) => pt && !isNaN(Number(pt.v)));
    if (!pts.length) {
      return `<div class="series-card-spark is-empty muted">暂无数据</div>`;
    }
    const w = 160, h = 48, padX = 2, padY = 4;
    const vals = pts.map((pt) => Number(pt.v));
    const maxY = Math.max.apply(null, vals);
    const minY = Math.min.apply(null, vals);
    const span = Math.max(maxY - minY, 1);
    const n = Math.max(pts.length - 1, 1);
    let d = "";
    pts.forEach((pt, i) => {
      const x = padX + (i / n) * (w - padX * 2);
      const y = h - padY - ((Number(pt.v) - minY) / span) * (h - padY * 2);
      d += (d ? " L" : "M") + x.toFixed(1) + "," + y.toFixed(1);
    });
    const color = (series && series.color) || "#0a84ff";
    const label = esc((series && (series.name || series.reference)) || "序列");
    return `<svg class="series-card-spark" viewBox="0 0 ${w} ${h}" width="100%" height="${h}" preserveAspectRatio="none" role="img" aria-label="${label}">
      <path d="${d}" fill="none" stroke="${esc(color)}" stroke-width="1.75" stroke-linejoin="round" stroke-linecap="round"></path>
    </svg>`;
  }

  function resolveBoundSeries(ref) {
    const key = String(ref || "");
    if (!key) return null;
    const all = (window.DATA && window.DATA.series) || [];
    return all.find((s) => String(s.reference) === key || String(s.id) === key) || null;
  }

  function renderOneSeriesCard(series, part, ctx, view) {
    ctx = ctx || { canSelect: false, selected: new Set() };
    const last = latestSeriesPoint(series);
    const unit = series.unit || "";
    const valueText = last
      ? (esc(last.v) + (unit ? " " + esc(unit) : ""))
      : "—";
    const titleColor = String(((part && part.theme) || {}).titleColor || "").trim();
    const titleStyle = titleColor ? ` style="color:${esc(titleColor)}"` : "";
    const key = String(series.reference || series.id || "");
    const isSel = ctx.canSelect && ctx.selected.has(key);
    const partId = part && part.id != null && String(part.id) !== "" ? String(part.id) : "";
    const live = !!(view && declaredOn(view) && partId);
    const acts = live ? actionsOf(part) : [];
    const titleEdit = live && canEditField("series-card", part, "title");
    const titleText = (part && part.title != null && String(part.title) !== "")
      ? String(part.title)
      : String((series && (series.name || series.reference)) || "未命名序列");
    const titleInner = titleEdit || (part && part.titleRuns) ? renderRunsHtml(part && part.titleRuns, titleText) : esc(titleText);
    const titleHtml = titleEdit
      ? `<div class="entry-name series-card-title decl-editable"${titleStyle}${editAttrs(editSpec(part), "title")}>${titleInner}</div>`
      : `<div class="entry-name series-card-title"${titleStyle}>${titleInner}</div>`;
    const cls = ["entry", "view-card", "series-card", ctx.canSelect ? "has-check is-selectable" : "", isSel ? "is-selected" : "", (live && (titleEdit || acts.length)) ? "is-declared" : ""]
      .filter(Boolean).join(" ");
    const idAttr = partId ? ` data-part-id="${esc(partId)}"` : "";
    return `<article class="${cls}" data-id="${esc(key)}" data-ref="${esc(key)}" data-part-type="series-card"${idAttr} tabindex="0">
        ${ctx.canSelect ? checkBox(isSel) : ""}
        ${titleHtml}
        ${renderSparkline(series)}
        <div class="entry-foot series-card-value">${valueText}</div>
        ${renderDeclActions(inlineActions(acts))}
        ${renderDeclDock(dockActions(acts, "sticky"), "sticky")}
      </article>`;
  }
  function renderTable(view, arts) {
    if (seriesRefsOf(view).length) return renderSeriesTable(view);
    const rows = arts.map((a) => {
      const classes = (a.classes || []).map(esc).join("、") || "—";
      const signals = (a.signals || []).map(esc).join("、") || "—";
      return `<tr><td class="row-name">${esc(a.name)}</td>
        <td class="muted small" style="max-width:220px;word-break:break-all">${esc(a.reference || "")}</td>
        <td>${classes}</td><td>${signals}</td><td>${esc(a.kind || "—")}</td></tr>`;
    }).join("") || `<tr><td colspan="5" class="muted empty">暂无匹配 Artifact</td></tr>`;
    const html = `<div class="table-wrap"><table class="view-table">
      <thead><tr><th>名称</th><th>Reference</th><th>类</th><th>信号</th><th>类型</th></tr></thead>
      <tbody>${rows}</tbody></table></div>`;
    return cardShell(view, html);
  }

  function boardStatus(a) {
    const ont = a.ontology || {};
    const s = String(ont.status || "todo").toLowerCase();
    return (s === "doing" || s === "done" || s === "todo") ? s : "todo";
  }

  function renderBoard(view, arts) {
    const cols = [
      { key: "todo", label: "待办" },
      { key: "doing", label: "进行中" },
      { key: "done", label: "完成" },
    ];
    const buckets = { todo: [], doing: [], done: [] };
    arts.forEach((a) => { buckets[boardStatus(a)].push(a); });
    const colsHtml = cols.map((c) => {
      const cards = buckets[c.key].map((a) =>
        `<div class="board-card" data-id="${esc(a.id || "")}" data-ref="${esc(a.reference || "")}" data-name="${esc(a.name || "")}">
          <div class="board-card-title">${esc(a.name)}</div>
          <div class="muted small">${esc(a.reference || "")}</div>
        </div>`).join("");
      return `<div class="board-col" data-col="${c.key}">
        <div class="board-col-head">${esc(c.label)} <span class="muted">${buckets[c.key].length}</span></div>
        <div class="board-col-body" data-sortable>${cards}</div>
      </div>`;
    }).join("");
    return cardShell(view, `<div class="board-grid">${colsHtml}</div>`);
  }

  function renderGallery(view, arts) {
    const cards = arts.map((a) =>
      `<article class="entry"><strong>${esc(a.name)}</strong>
        <span class="muted small">${esc((a.classes || []).join(" · ") || "未分类")}</span>
        <span class="muted small" style="word-break:break-all">${esc(a.reference || "")}</span>
      </article>`).join("") || `<p class="muted empty">暂无卡片</p>`;
    return cardShell(view, `<div class="entries">${cards}</div>`);
  }

  function normalizeTreeNodes(raw) {
    if (!Array.isArray(raw) || !raw.length) return [];
    const hasParent = raw.some((n) => n && n.parent);
    const hasChildren = raw.some((n) => n && Array.isArray(n.children) && n.children.length);
    if (hasParent && !hasChildren) {
      const byId = {};
      raw.forEach((n) => { if (n && n.id != null) byId[n.id] = Object.assign({}, n, { children: [] }); });
      const roots = [];
      raw.forEach((n) => {
        if (!n || n.id == null || !byId[n.id]) return;
        const node = byId[n.id];
        if (n.parent && byId[n.parent]) byId[n.parent].children.push(node);
        else roots.push(node);
      });
      return roots;
    }
    return raw;
  }

  function treeFromOntology(items) {
    const arts = items || [];
    const hasParent = arts.some((a) => a && a.ontology && a.ontology.parent);
    if (hasParent) {
      const keyOf = (a) => String((a && (a.reference || a.id)) || "");
      const byKey = {};
      arts.forEach((a) => {
        const k = keyOf(a);
        if (!k) return;
        byKey[k] = {
          id: k,
          name: a.name,
          icon: (a.ontology && a.ontology.icon) || "",
          reference: a.reference,
          children: [],
        };
      });
      const roots = [];
      arts.forEach((a) => {
        const k = keyOf(a);
        const node = byKey[k];
        if (!node) return;
        const parent = a.ontology && a.ontology.parent;
        if (parent && byKey[parent]) byKey[parent].children.push(node);
        else roots.push(node);
      });
      return roots;
    }
    const byClass = {};
    arts.forEach((a) => {
      const classes = (a.classes && a.classes.length) ? a.classes : ["未分类"];
      classes.forEach((cn) => {
        (byClass[cn] = byClass[cn] || []).push(a);
      });
    });
    const classNodes = Object.keys(byClass).sort().map((cn) => ({
      id: "class:" + cn,
      name: cn,
      icon: "📂",
      className: cn,
      children: byClass[cn].map((a) => ({
        id: a.reference || a.id,
        name: a.name,
        icon: (a.ontology && a.ontology.icon) || "",
        reference: a.reference,
      })),
    }));
    return [{
      id: "workspace",
      name: "工作台",
      icon: "🗂️",
      children: [{ id: "classes", name: "类", icon: "📚", children: classNodes }],
    }];
  }

  function nodeHref(node, items) {
    if (!node) return "";
    if (node.href) return String(node.href);
    const classes = (window.DATA && window.DATA.classes) || [];
    const className = node.className || (node.id && String(node.id).indexOf("class:") === 0 ? String(node.id).slice(6) : "");
    if (className) {
      const c = classes.find((x) => x.name === className || x.id === className);
      if (c) return "overview-ledger.html?id=" + encodeURIComponent(c.id);
    }
    if (node.reference || node.artifact) {
      const ref = String(node.reference || node.artifact);
      const arts = items || (window.DATA && window.DATA.platformArtifacts) || [];
      const a = arts.find((x) => String(x.reference) === ref || String(x.id) === ref);
      if (a && a.id) return "#a-" + a.id;
    }
    return "";
  }

  function expandedSetOf(view) {
    const state = (view && view.state) || {};
    if (!Object.prototype.hasOwnProperty.call(state, "expanded") || state.expanded == null) {
      return null;
    }
    return new Set((Array.isArray(state.expanded) ? state.expanded : []).map(String));
  }

  function renderTreeNode(node, items, selected, depth, expanded, ctx) {
    const kids = Array.isArray(node.children) ? node.children : [];
    const key = String(node.id || node.reference || node.name || "");
    const href = nodeHref(node, items);
    const icon = node.icon
      ? `<span class="view-tree-icon">${esc(node.icon)}</span>`
      : `<span class="view-tree-dot"></span>`;
    const isSel = selected.has(key);
    const open = !kids.length || !expanded || expanded.has(key);
    const toggle = kids.length
      ? `<button type="button" class="view-tree-toggle" aria-expanded="${open ? "true" : "false"}" aria-label="展开或收起">${open ? "▾" : "▸"}</button>`
      : `<span class="view-tree-toggle is-leaf"></span>`;
    const childHtml = kids.length
      ? `<div class="view-tree-children">${kids.map((c) => renderTreeNode(c, items, selected, depth + 1, expanded, ctx)).join("")}</div>`
      : "";
    const live = !!(ctx && ctx.declared);
    const nameEdit = live && ctx.editName;
    const nameText = node.name || key;
    const nameHtml = nameEdit
      ? `<span class="view-tree-name decl-editable"${editAttrs(ctx.spec, "items[].text")}>${esc(nameText)}</span>`
      : `<span class="view-tree-name">${esc(nameText)}</span>`;
    const itemActs = live ? inlineActions((ctx.acts || []).filter((a) => a.op === "remove-item" || a.op === "reorder")) : [];
    const cls = ["view-tree-node", isSel ? "is-selected" : "", kids.length ? "has-kids" : "is-leaf", (kids.length && !open) ? "is-collapsed" : "", live ? "is-declared" : ""].filter(Boolean).join(" ");
    return `<div class="${cls}" data-id="${esc(key)}" data-node-id="${esc(key)}" data-href="${esc(href)}" style="--depth:${depth}" tabindex="0">
      <div class="view-tree-row">${toggle}${icon}${nameHtml}${renderDeclActions(itemActs)}</div>
      ${childHtml}
    </div>`;
  }

  function renderTree(view, items, part) {
    part = part || findPartOfTypes(view.parts || [], ["tree"]) || {};
    const explicit = Array.isArray(part.nodes) && part.nodes.length;
    let nodes = normalizeTreeNodes(part.nodes || view.nodes || []);
    if (!nodes.length) nodes = treeFromOntology(items);
    const selected = new Set(((view.state || {}).selection || []).map(String));
    const expanded = expandedSetOf(view);
    const live = !!(declaredOn(view) && explicit);
    const ctx = {
      declared: live,
      editName: live && (canEditField("tree", part, "items[].text") || canEditField("tree", part, "name")),
      spec: live ? editSpec(part) : null,
      acts: live ? actionsOf(part) : [],
    };
    const html = nodes.map((n) => renderTreeNode(n, items, selected, 0, expanded, ctx)).join("")
      || `<p class="muted empty">暂无节点</p>`;
    const partActs = live ? renderDeclActions(inlineActions((ctx.acts || []).filter((a) => a.op === "append-item"))) : "";
    return cardShell(view, `<div class="view-tree">${html}${partActs}</div>`);
  }

  function renderDocBlock(b, ctx) {
    if (!b) return "";
    ctx = ctx || { declared: false, partType: "doc-block" };
    const bid = b.id != null && String(b.id) !== "" ? String(b.id) : "";
    const live = !!(ctx.declared && (bid || ctx.emptyWritable));
    const spec = live ? (editSpec(b) || editSpec(ctx.part)) : null;
    const textEdit = live && canEditField(ctx.partType, b, "text", ctx.part);
    const itemsEdit = live && canEditField(ctx.partType, b, "items[].text", ctx.part);
    const allActs = live ? actionsOf(b) : [];
    const blockActs = inlineActions(allActs.filter((a) => a.op !== "remove-item"));
    const itemActs = inlineActions(allActs.filter((a) => a.op === "remove-item"));
    const idAttr = bid ? ` data-block-id="${esc(bid)}"` : "";
    const liveCls = (textEdit || itemsEdit || allActs.length) ? " is-declared" : "";
    const textInner = renderRunsHtml(b.runs, b.text || "");
    if (b.type === "heading") {
      const h = textEdit
        ? `<h3 class="view-doc-h decl-editable" title="${esc(b.text || "")}"${editAttrs(spec, "text")}>${textInner}</h3>`
        : `<h3 class="view-doc-h">${textInner}</h3>`;
      return `<div class="view-doc-block${liveCls}" data-type="heading"${idAttr}>${h}${renderDeclActions(blockActs)}</div>`;
    }
    if (b.type === "paragraph") {
      const p = textEdit
        ? `<p class="view-doc-p decl-editable" title="${esc(b.text || "")}"${editAttrs(spec, "text")}>${textInner}</p>`
        : `<p class="view-doc-p">${textInner}</p>`;
      return `<div class="view-doc-block${liveCls}" data-type="paragraph"${idAttr}>${p}${renderDeclActions(blockActs)}</div>`;
    }
    if (b.type === "list") {
      const lis = (b.items || []).map((it, i) => {
        const text = itemTextOf(it);
        const iid = it && typeof it === "object" && it.id != null && String(it.id) !== "" ? String(it.id) : "";
        const itemAttr = ` data-item-index="${i}"${iid ? ` data-item-id="${esc(iid)}"` : ""}`;
        const inner = renderRunsHtml(itemRunsOf(it), text);
        const textHtml = itemsEdit
          ? `<span class="decl-editable" title="${esc(text)}"${editAttrs(spec, "items[].text")}>${inner}</span>`
          : `<span>${inner}</span>`;
        const rm = itemActs.length ? renderDeclActions(itemActs) : "";
        return `<li${itemAttr}>${textHtml}${rm}</li>`;
      }).join("");
      return `<div class="view-doc-block${liveCls}" data-type="list"${idAttr}>
        <ul class="view-doc-list">${lis}</ul>
        ${renderDeclActions(blockActs)}
      </div>`;
    }
    return "";
  }

  function collectDocDockActions(part, kind) {
    const lists = [dockActions(actionsOf(part), kind)];
    ((part && part.blocks) || []).forEach((b) => lists.push(dockActions(actionsOf(b), kind)));
    return mergeActions(lists);
  }

  function renderDoc(view, part) {
    part = part || findPartOfTypes(view.parts || [], ["doc-block", "doc"]) || {};
    const accent = accentOf(view) || "#bf5af2";
    const blocks = part.blocks || view.blocks || [];
    const ctx = { declared: declaredOn(view), partType: part.type === "doc" ? "doc" : "doc-block", part: part };
    const writable = !!(ctx.declared && (canEditField(ctx.partType, part, "text", part) || docEditTemplate(part)));
    ctx.emptyWritable = writable && !(blocks || []).length;
    const html = (blocks || []).length
      ? (blocks || []).map((b) => renderDocBlock(b, ctx)).join("")
      : (ctx.emptyWritable
        ? renderDocBlock({ id: "", type: "paragraph", text: "" }, ctx)
        : `<p class="muted empty view-doc-empty">暂无说明</p>`);
    const sticky = ctx.declared ? collectDocDockActions(part, "sticky") : [];
    const onSelect = ctx.declared ? collectDocDockActions(part, "on-select") : [];
    return cardShell(view, `<div class="view-doc" style="--view-accent:${esc(accent)}">${html}${renderDeclDock(sticky, "sticky")}${renderDeclDock(onSelect, "on-select")}</div>`);
  }

  function collectTimes(series) {
    const times = [];
    const seen = {};
    (series || []).forEach((s) => {
      (s.points || []).forEach((pt) => {
        if (!pt || pt.t == null) return;
        const t = String(pt.t);
        if (!seen[t]) { seen[t] = true; times.push(t); }
      });
    });
    times.sort();
    return times;
  }

  const MAGNITUDE_SPLIT_RATIO = 5;

  function groupSeriesByUnit(series) {
    const groups = [];
    const index = {};
    (series || []).forEach((s) => {
      const unit = (s && s.unit != null && String(s.unit) !== "") ? String(s.unit) : "";
      if (!index[unit]) {
        index[unit] = { unit: unit, series: [] };
        groups.push(index[unit]);
      }
      index[unit].series.push(s);
    });
    return groups;
  }

  function seriesMax(s) {
    let m = -Infinity;
    ((s && s.points) || []).forEach((pt) => {
      const v = Number(pt && pt.v);
      if (!isNaN(v) && v > m) m = v;
    });
    return m;
  }

  function seriesRefOf(s) {
    return String((s && (s.reference || s.id)) || "");
  }

  function hiddenSeriesOf(view) {
    const raw = ((view && view.state) || {}).hiddenSeries;
    if (!Array.isArray(raw)) return [];
    return raw.map(String).filter(Boolean);
  }

  function seriesRefsKey(view) {
    return seriesRefsOf(view).slice().sort().join("\n");
  }

  function sameSeriesRefs(a, b) {
    const ka = seriesRefsKey(a);
    const kb = seriesRefsKey(b);
    return !!ka && ka === kb;
  }

  function siblingViewsBySeries(view) {
    const key = seriesRefsKey(view);
    if (!key) return [];
    const all = (window.DATA && window.DATA.views) || [];
    const ref = String((view && view.reference) || "");
    return all.filter((v) => v && String(v.reference || "") !== ref && seriesRefsKey(v) === key);
  }

  function effectiveHiddenSeries(view) {
    const seen = {};
    const out = [];
    function add(list) {
      (list || []).forEach((r) => {
        const s = String(r);
        if (!s || seen[s]) return;
        seen[s] = true;
        out.push(s);
      });
    }
    add(hiddenSeriesOf(view));
    siblingViewsBySeries(view).forEach((v) => add(hiddenSeriesOf(v)));
    return out;
  }

  function artifactHref(item) {
    if (!item) return "";
    if (item.id) return "#a-" + item.id;
    if (item.reference) return "#a-" + item.reference;
    return "";
  }

  function readDateField(obj, key) {
    if (!obj || obj[key] == null || obj[key] === "") return null;
    const t = Date.parse(obj[key]);
    if (isNaN(t)) return null;
    return { t: t, label: String(obj[key]), key: key };
  }

  function artifactDates(item) {
    const bags = [item, (item && item.ontology) || {}, (item && item.fields) || {}];
    const startKeys = ["start", "startAt", "started", "begin", "created", "createdAt"];
    const endKeys = ["end", "endAt", "due", "dueAt", "updated", "updatedAt", "date"];
    let start = null;
    let end = null;
    bags.forEach((bag) => {
      startKeys.forEach((k) => { if (!start) start = readDateField(bag, k); });
      endKeys.forEach((k) => {
        const d = readDateField(bag, k);
        if (d && !end) end = d;
      });
    });
    if (start && !end) end = start;
    if (!start && end) start = end;
    return { start: start, end: end };
  }

  function shortDateLabel(label) {
    const s = String(label || "");
    const m = s.match(/(\d{4})-(\d{2})-(\d{2})/);
    if (m) return m[2] + "-" + m[3];
    return s;
  }

  function shortFromT(t) {
    const d = new Date(t);
    const m = String(d.getUTCMonth() + 1).padStart(2, "0");
    const day = String(d.getUTCDate()).padStart(2, "0");
    return m + "-" + day;
  }

  function dateRangeLabel(start, end) {
    if (!start) return "";
    const a = shortDateLabel(start.label) || shortFromT(start.t);
    const b = end ? (shortDateLabel(end.label) || shortFromT(end.t)) : a;
    if (!a) return "";
    return b && b !== a ? a + "–" + b : a;
  }

  function renderDateAxis(minT, maxT, leftPct, spanPct) {
    if (!(maxT > minT)) return "";
    const span = maxT - minT;
    const ticks = [minT, minT + span / 2, maxT];
    const seen = {};
    const html = ticks.map((t, i) => {
      const label = shortFromT(t);
      if (seen[label] && i !== 0 && i !== ticks.length - 1) return "";
      seen[label] = true;
      const pct = leftPct + ((t - minT) / span) * spanPct;
      let anchor = "center";
      if (i === 0) anchor = "start";
      if (i === ticks.length - 1) anchor = "end";
      return `<span class="tl-axis-tick" data-anchor="${anchor}" style="left:${pct}%">${esc(label)}</span>`;
    }).join("");
    return `<div class="tl-axis">${html}</div>`;
  }

  function statusLaneWidth(item) {
    const s = String(((item && item.ontology) || {}).status || "").toLowerCase();
    if (s === "done" || s === "完成") return 100;
    if (s === "doing" || s === "进行中") return 66;
    if (s === "todo" || s === "待办") return 33;
    return 50;
  }

  function splitByMagnitude(series, ratioThreshold) {
    const threshold = ratioThreshold == null ? MAGNITUDE_SPLIT_RATIO : ratioThreshold;
    const list = series || [];
    if (list.length <= 1) return [list.slice()];
    const indexed = list.map((s, i) => {
      let m = seriesMax(s);
      if (m === -Infinity) m = 0;
      return { s: s, i: i, max: m };
    });
    indexed.sort((a, b) => a.max - b.max || a.i - b.i);

    function split(chunk) {
      if (chunk.length <= 1) return [chunk];
      let bestI = -1;
      let bestRatio = 0;
      for (let i = 1; i < chunk.length; i++) {
        const a = chunk[i - 1].max;
        const b = chunk[i].max;
        let ratio;
        if (a <= 0 && b <= 0) ratio = 1;
        else if (a <= 0) ratio = Infinity;
        else ratio = b / a;
        if (ratio > bestRatio) {
          bestRatio = ratio;
          bestI = i;
        }
      }
      if (bestI < 0 || bestRatio < threshold) return [chunk];
      return split(chunk.slice(0, bestI)).concat(split(chunk.slice(bestI)));
    }

    return split(indexed).map((chunk) => {
      return chunk.slice().sort((a, b) => a.i - b.i).map((x) => x.s);
    });
  }

  function scaleName(index, total) {
    if (total <= 1) return "";
    if (total === 2) return index === 0 ? "low" : "high";
    if (total === 3) return index === 0 ? "low" : (index === 1 ? "mid" : "high");
    return "g" + (index + 1);
  }

  function scaleLabel(scale) {
    if (scale === "low") return "小量级";
    if (scale === "mid") return "中量级";
    if (scale === "high") return "大量级";
    return "";
  }

  function panelValueRange(series) {
    let lo = Infinity;
    let hi = -Infinity;
    (series || []).forEach((s) => ((s && s.points) || []).forEach((pt) => {
      const v = Number(pt && pt.v);
      if (!isNaN(v)) {
        if (v < lo) lo = v;
        if (v > hi) hi = v;
      }
    }));
    if (lo === Infinity) return null;
    return { min: lo, max: hi };
  }

  function panelLabel(unit, scale, series, split) {
    const unitText = unit ? ("单位 " + unit) : "未标注单位";
    if (!split) return unitText;
    const range = panelValueRange(series);
    const rangeText = range ? ("（" + Math.round(range.min) + "–" + Math.round(range.max) + "）") : "";
    const sl = scaleLabel(scale);
    if (sl) return unitText + "·" + sl + rangeText;
    return unitText + rangeText;
  }

  function groupTrendSeries(series, ratioThreshold) {
    const out = [];
    groupSeriesByUnit(series).forEach((g) => {
      const chunks = splitByMagnitude(g.series, ratioThreshold);
      const split = chunks.length > 1;
      chunks.forEach((chunk, i) => {
        const scale = scaleName(i, chunks.length);
        out.push({
          unit: g.unit,
          scale: scale,
          split: split,
          series: chunk,
          label: panelLabel(g.unit, scale, chunk, split),
        });
      });
    });
    return out;
  }

  function renderTrendPanel(series, times, unit, opts) {
    opts = opts || {};
    const hidden = {};
    (opts.hidden || []).forEach((r) => { hidden[String(r)] = true; });
    const visible = (series || []).filter((s) => !hidden[seriesRefOf(s)]);
    const vals = [];
    visible.forEach((s) => (s.points || []).forEach((pt) => {
      const v = Number(pt && pt.v);
      if (!isNaN(v)) vals.push(v);
    }));
    const w = 640, h = 180, padL = 48, padR = 16, padT = 16, padB = 28;
    const maxY = Math.max.apply(null, vals.concat([1]));
    const minY = Math.min.apply(null, vals.length ? vals : [0]);
    const span = Math.max(maxY - minY, 1);
    const xOf = (t) => {
      const i = times.indexOf(String(t));
      const n = Math.max(times.length - 1, 1);
      return padL + (Math.max(i, 0) / n) * (w - padL - padR);
    };
    const yOf = (v) => h - padB - ((Number(v) - minY) / span) * (h - padT - padB);
    const paths = visible.map((s) => {
      const pts = (s.points || []).slice().sort((a, b) => String(a.t).localeCompare(String(b.t)));
      const color = s.color || "#0a84ff";
      let d = "";
      const dots = pts.map((pt) => {
        const x = xOf(pt.t).toFixed(1);
        const y = yOf(pt.v).toFixed(1);
        d += (d ? " L" : "M") + x + "," + y;
        return `<circle cx="${x}" cy="${y}" r="3" fill="${esc(color)}"></circle>`;
      }).join("");
      return `<path d="${d}" fill="none" stroke="${esc(color)}" stroke-width="2"></path>${dots}`;
    }).join("");
    const uniq = [];
    [times[0], times[Math.floor(times.length / 2)], times[times.length - 1]].forEach((t) => {
      if (t && uniq.indexOf(t) < 0) uniq.push(t);
    });
    const axisX = uniq.map((t) =>
      `<text x="${xOf(t).toFixed(1)}" y="${h - 8}" text-anchor="middle" style="fill:var(--muted)" font-size="10">${esc(t)}</text>`
    ).join("");
    const legend = series.map((s) => {
      const sref = seriesRefOf(s);
      const isHidden = !!(sref && hidden[sref]);
      const cls = "trend-legend-item" + (isHidden ? " is-hidden" : "");
      return `<span class="${cls}" data-series="${esc(sref)}" role="button" tabindex="0" title="显示／隐藏序列">` +
        `<i style="background:${esc(s.color || "#0a84ff")}"></i>${esc(s.name || s.reference)}</span>`;
    }).join("");
    const unitText = opts.label || (unit ? ("单位 " + unit) : "未标注单位");
    const scaleAttr = opts.scale ? ` data-scale="${esc(opts.scale)}"` : "";
    return `<div class="trend-panel trend-wrap" data-unit="${esc(unit)}"${scaleAttr}>
      <div class="trend-panel-head">
        <span class="trend-unit">${esc(unitText)}</span>
        <div class="trend-legend">${legend}</div>
      </div>
      <svg viewBox="0 0 ${w} ${h}" width="100%" height="${h}" role="img" aria-label="趋势图 ${esc(unitText)}">
        <text x="4" y="${padT + 8}" style="fill:var(--muted)" font-size="10">${esc(String(Math.round(maxY)))}</text>
        <text x="4" y="${h - padB}" style="fill:var(--muted)" font-size="10">${esc(String(Math.round(minY)))}</text>
        ${paths}
        ${axisX}
      </svg>
    </div>`;
  }

  function renderSeriesTrend(view) {
    const series = boundSeries(view);
    if (!series.length) {
      return cardShell(view, `<p class="muted empty">未绑定序列</p>`);
    }
    const times = collectTimes(series);
    const hidden = hiddenSeriesOf(view);
    const groups = groupTrendSeries(series);
    const panels = groups.map((g) => renderTrendPanel(g.series, times, g.unit, {
      label: g.label,
      scale: g.scale,
      hidden: hidden,
    })).join("");
    return cardShell(view, `<div class="trend-panels">${panels}</div>`);
  }

  function renderSeriesTable(view) {
    const series = boundSeries(view);
    if (!series.length) {
      return cardShell(view, `<p class="muted empty">未绑定序列</p>`);
    }
    const hiddenSet = {};
    effectiveHiddenSeries(view).forEach((r) => { hiddenSet[r] = true; });
    const visible = series.filter((s) => !hiddenSet[seriesRefOf(s)]);
    const hiddenCount = series.length - visible.length;
    const times = collectTimes(series);
    const colCount = 4 + times.length;
    const headDays = times.map((t) => {
      const short = (t.length >= 10) ? t.slice(5) : t;
      return `<th class="num">${esc(short)}</th>`;
    }).join("");
    const head = `<th>序列</th><th>单位</th>${headDays}<th class="num">最近值</th><th>最近日期</th>`;
    const rows = visible.map((s) => {
      const map = {};
      (s.points || []).forEach((pt) => { if (pt && pt.t != null) map[String(pt.t)] = pt.v; });
      const lastT = times.filter((t) => map[t] != null && map[t] !== "").pop() || "";
      const lastV = lastT !== "" && map[lastT] != null ? map[lastT] : "—";
      const cells = times.map((t) => `<td class="num">${map[t] != null ? esc(map[t]) : "—"}</td>`).join("");
      const swatch = `<span class="series-swatch" style="background:${esc(s.color || "#0a84ff")}"></span>`;
      return `<tr><td class="row-name">${swatch}${esc(s.name || s.reference)}</td><td>${esc(s.unit || "—")}</td>${cells}<td class="num">${esc(lastV)}</td><td>${esc(lastT || "—")}</td></tr>`;
    }).join("") || `<tr><td colspan="${colCount}" class="muted empty">序列均已按图例隐藏</td></tr>`;
    const note = hiddenCount
      ? `<p class="muted small series-hidden-note">已按图例隐藏 ${hiddenCount} 条序列（刷新后仍隐藏）</p>`
      : "";
    const html = `${note}<div class="table-wrap"><table class="view-table">
      <thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table></div>`;
    return cardShell(view, html);
  }

  function renderTrend(view) {
    if (seriesRefsOf(view).length) return renderSeriesTrend(view);
    return cardShell(view, `<p class="muted empty">未绑定序列</p>`);
  }

  const NARROW_SEG_PCT = 18;

  function renderUndatedRow(items) {
    if (!items || !items.length) return "";
    const chips = items.map((a) => {
      const href = artifactHref(a);
      const tag = href ? "a" : "div";
      const extra = href ? ` href="${esc(href)}"` : "";
      const title = esc(a.name || a.reference || "");
      return `<${tag} class="tl-undated-chip" title="${title}" data-href="${esc(href)}"${extra}>${esc(a.name || a.reference || "未命名")}</${tag}>`;
    }).join("");
    return `<div class="tl-undated">
      <div class="tl-undated-label">未标日期</div>
      <div class="tl-undated-row">${chips}</div>
    </div>`;
  }

  function renderTimelineSeg(item, left, width, range) {
    const href = artifactHref(item);
    const title = esc(item.name || "") + (range ? " · " + esc(range) : "");
    const tag = href ? "a" : "div";
    const extra = href ? ` href="${esc(href)}"` : "";
    const narrow = width < NARROW_SEG_PCT;
    const date = (range && !narrow) ? `<span class="tl-seg-date">${esc(range)}</span>` : "";
    const cls = "tl-seg" + (narrow ? " is-narrow" : "");
    return `<${tag} class="${cls}" style="left:${left}%;width:${width}%" title="${title}" data-href="${esc(href)}"${extra}>
        <span class="tl-seg-name">${esc(item.name || item.reference || "")}</span>${date}
      </${tag}>`;
  }

  function renderTimeline(view, arts) {
    const items = (arts || []).slice();
    if (!items.length) {
      return cardShell(view, `<p class="muted empty">暂无对象</p>`);
    }
    const dated = [];
    const undated = [];
    items.forEach((a) => {
      const d = artifactDates(a);
      if (d.start) dated.push({ item: a, start: d.start, end: d.end });
      else undated.push(a);
    });
    if (!dated.length) {
      const html = items.map((a, i) => {
        const left = 4 + i * (92 / Math.max(items.length, 1));
        const width = Math.max(10, 80 / Math.max(items.length, 1));
        return renderTimelineSeg(a, left, width, "");
      }).join("");
      const note = `<p class="muted small tl-note">按店内顺序（对象暂无日期）</p>`;
      return cardShell(view, `${note}<div class="tl-wrap"><div class="tl-track">${html}</div></div>`);
    }
    let minT = Infinity;
    let maxT = -Infinity;
    dated.forEach((x) => {
      minT = Math.min(minT, x.start.t);
      if (x.end) maxT = Math.max(maxT, x.end.t);
      else maxT = Math.max(maxT, x.start.t);
    });
    if (maxT <= minT) maxT = minT + 86400000;
    const span = maxT - minT;
    const html = dated.map((x) => {
      const a = x.start.t;
      const b = (x.end && x.end.t > a) ? x.end.t : a;
      const left = 4 + ((a - minT) / span) * 92;
      let width = Math.max(8, ((b - a) / span) * 92);
      if (b === a) width = Math.max(10, (92 / Math.max(dated.length, 1)) * 0.6);
      return renderTimelineSeg(x.item, left, width, dateRangeLabel(x.start, x.end));
    }).join("");
    const axis = renderDateAxis(minT, maxT, 4, 92);
    const note = undated.length
      ? `<p class="muted small tl-note">按对象日期排列；未标日期的对象不画在时间轴上</p>`
      : `<p class="muted small tl-note">按对象日期排列</p>`;
    return cardShell(view, `${note}<div class="tl-wrap"><div class="tl-track">${html}</div>${axis}</div>${renderUndatedRow(undated)}`);
  }

  function declaredParallelLanes(view, arts) {
    const part = findPartOfTypes((view && view.parts) || [], ["parallel"]);
    const declared = part && (part.lanes || part.items);
    if (!Array.isArray(declared) || !declared.length) return null;
    return declared.map((lane) => {
      if (!lane || typeof lane !== "object") return { name: String(lane) };
      const ref = lane.reference || lane.ref || lane.artifact || lane.id;
      const hit = (arts || []).find((a) =>
        String(a.reference) === String(ref) || String(a.id) === String(ref) ||
        (lane.name && String(a.name) === String(lane.name))
      );
      return hit || lane;
    });
  }

  function renderParallelLane(a, bar) {
    const href = artifactHref(a);
    const tag = href ? "a" : "div";
    const extra = href ? ` href="${esc(href)}"` : "";
    return `<${tag} class="parallel-lane" data-href="${esc(href)}"${extra}>
        <span class="parallel-label">${esc(a.name || a.reference || "未命名")}</span>
        <div class="parallel-track">
          <div class="parallel-bar" style="margin-left:${bar.left}%;width:${bar.width}%"></div>
        </div>
        <span class="muted small parallel-hint">${esc(bar.hint)}</span>
      </${tag}>`;
  }

  function renderParallel(view, arts) {
    const lanes = declaredParallelLanes(view, arts) || (arts || []).slice();
    if (!lanes.length) {
      return cardShell(view, `<p class="muted empty">暂无对象</p>`);
    }
    const dated = [];
    const undated = [];
    lanes.forEach((a) => {
      const d = artifactDates(a);
      if (d.start) dated.push({ item: a, dates: d });
      else undated.push(a);
    });
    if (!dated.length) {
      const html = lanes.map((a) => {
        const st = String(((a && a.ontology) || {}).status || "");
        const hint = st ? ("状态 " + st) : "无状态";
        return renderParallelLane(a, { left: 0, width: statusLaneWidth(a), hint: hint });
      }).join("");
      return cardShell(view, `<div class="parallel-wrap">${html}</div>`);
    }
    let minT = Infinity;
    let maxT = -Infinity;
    dated.forEach((x) => {
      const d = x.dates;
      minT = Math.min(minT, d.start.t);
      if (d.end) maxT = Math.max(maxT, d.end.t);
      else maxT = Math.max(maxT, d.start.t);
    });
    if (maxT <= minT) maxT = minT + 86400000;
    const span = maxT - minT;
    const html = dated.map((x) => {
      const d = x.dates;
      const aT = d.start.t;
      const bT = d.end && d.end.t > aT ? d.end.t : aT;
      const left = ((aT - minT) / span) * 100;
      let width = ((bT - aT) / span) * 100;
      if (width < 8) width = 8;
      const hint = d.start.label + (d.end && d.end.label !== d.start.label ? "–" + d.end.label : "");
      return renderParallelLane(x.item, { left: left, width: width, hint: hint });
    }).join("");
    const axis = (maxT > minT)
      ? `<div class="parallel-axis-row"><span class="parallel-label"></span>${renderDateAxis(minT, maxT, 0, 100)}<span class="muted small parallel-hint"></span></div>`
      : "";
    const note = undated.length
      ? `<p class="muted small tl-note">按对象日期排列；未标日期的对象不画在时间轴上</p>`
      : "";
    return cardShell(view, `${note}<div class="parallel-wrap">${axis}${html}</div>${renderUndatedRow(undated)}`);
  }

  function renderSignalState(view) {
    const states = [
      { k: "critical", label: "critical" },
      { k: "low", label: "low" },
      { k: "normal", label: "normal" },
    ];
    const html = `<div class="signal-state-row">${states.map((s) =>
      `<button type="button" class="signal-state-chip ${s.k}" data-state="${s.k}">${s.label}</button>`).join("")}</div>
      <p class="muted small">MVP 演示切换，不写回店</p>`;
    return cardShell(view, html);
  }

  function renderHarness(view) {
    return cardShell(view, `<p class="muted">用上方 @harness 输入框发需求；此积木为占位。</p>`);
  }

  function renderCanvasEmpty(view) {
    return cardShell(view, `<p class="muted empty">画布还没有零件</p>`);
  }

  function renderOne(view) {
    const items = bindItems(view);
    if (hasParts(view)) return renderFromParts(view, items);
    const brick = view.brick || "";
    if (!KNOWN[brick]) return renderUnsupported(view);
    if (brick === "canvas") return renderCanvasEmpty(view);
    if (brick === "table") return renderTable(view, items);
    if (brick === "board") return renderBoard(view, items);
    if (brick === "gallery") return renderGallery(view, items);
    if (brick === "trend") return renderTrend(view);
    // bind={} 或 refs=[] 且无 class：时间轴不绑全部 Artifact，显示「暂无对象」
    if (brick === "timeline") return renderTimeline(view, isEmptyArtifactBind(view.bind) ? [] : items);
    if (brick === "parallel") return renderParallel(view, items);
    if (brick === "signal-state") return renderSignalState(view);
    if (brick === "harness") return renderHarness(view);
    if (brick === "tree") return renderTree(view, items);
    if (brick === "doc") return renderDoc(view);
    return renderUnsupported(view);
  }

  function refreshColCounts(grid) {
    if (!grid) return;
    grid.querySelectorAll(".board-col").forEach((col) => {
      const n = col.querySelectorAll(".board-card").length;
      const span = col.querySelector(".board-col-head .muted");
      if (span) span.textContent = String(n);
    });
  }

  function localSetStatus(ref, id, name, status) {
    const list = (window.DATA && window.DATA.platformArtifacts) || [];
    list.forEach((a) => {
      if ((ref && a.reference === ref) || (id && a.id === id) || (name && a.name === name)) {
        a.ontology = a.ontology || {};
        a.ontology.status = status;
      }
    });
  }

  function showPersistError(section, message) {
    if (!section) return;
    let note = section.querySelector(".view-card-error");
    if (!note) {
      note = document.createElement("p");
      note.className = "view-card-error";
      const body = section.querySelector(".view-brick-body");
      if (body) body.appendChild(note);
      else section.appendChild(note);
    }
    note.textContent = message;
  }

  function normalizeEditableText(el) {
    return String((el && el.textContent) || "").replace(/\u00a0/g, " ").replace(/\s*\n\s*/g, " ").trim();
  }

  function collectDocBlocksFromDom(docEl) {
    const blocks = [];
    if (!docEl) return blocks;
    docEl.querySelectorAll(":scope > .view-doc-block").forEach((wrap) => {
      const type = wrap.dataset.type;
      if (type === "heading" || type === "paragraph") {
        const el = wrap.querySelector("[contenteditable]");
        blocks.push({ type: type, text: normalizeEditableText(el) });
      } else if (type === "list") {
        const items = Array.from(wrap.querySelectorAll("li [contenteditable]")).map(normalizeEditableText);
        blocks.push({ type: "list", items: items });
      }
    });
    return blocks;
  }

  function docBlocksOf(view) {
    const part = findPartOfTypes((view && view.parts) || [], ["doc-block", "doc"]);
    if (part && Array.isArray(part.blocks)) return part.blocks;
    if (Array.isArray(view && view.blocks)) return view.blocks;
    return [];
  }

  function partsWithDocBlocks(view, blocks) {
    const parts = JSON.parse(JSON.stringify((view && view.parts) || []));
    const part = findPartOfTypes(parts, ["doc-block", "doc"]);
    if (part) {
      part.blocks = blocks;
      return parts;
    }
    if (!parts.length) {
      return [{ id: "doc", type: "doc-block", blocks: blocks }];
    }
    parts.push({ id: "doc", type: "doc-block", blocks: blocks });
    return parts;
  }

  const declWriteChain = {};

  function cloneParts(view) {
    return JSON.parse(JSON.stringify((view && view.parts) || []));
  }

  function walkParts(list, fn) {
    (list || []).forEach((part, i, arr) => {
      if (!part || typeof part !== "object") return;
      fn(part, i, arr);
      if (Array.isArray(part.parts)) walkParts(part.parts, fn);
      if (Array.isArray(part.children)) walkParts(part.children, fn);
    });
  }

  function findPartById(parts, id) {
    let found = null;
    walkParts(parts, (p) => {
      if (!found && String(p.id || "") === String(id)) found = p;
    });
    return found;
  }

  function removePartById(parts, id) {
    const list = parts || [];
    for (let i = 0; i < list.length; i++) {
      const part = list[i];
      if (part && String(part.id || "") === String(id)) {
        list.splice(i, 1);
        return true;
      }
      if (part && Array.isArray(part.parts) && removePartById(part.parts, id)) return true;
      if (part && Array.isArray(part.children) && removePartById(part.children, id)) return true;
    }
    return false;
  }

  function findDocPart(parts) {
    return findPartOfTypes(parts, ["doc-block", "doc"]);
  }

  function newDeclId(prefix) {
    return String(prefix || "id") + "-" + Math.random().toString(36).slice(2, 8);
  }

  function moveInList(list, index, params) {
    if (!Array.isArray(list) || index < 0 || index >= list.length) return false;
    let to = index;
    if (params && params.index != null && String(params.index) !== "" && isFinite(Number(params.index))) to = Number(params.index);
    else {
      const dir = String((params && params.dir) || "down").toLowerCase();
      if (dir === "up") to = index - 1;
      else if (dir === "down") to = index + 1;
      else return false;
    }
    to = Math.max(0, Math.min(list.length - 1, to | 0));
    if (to === index) return false;
    const item = list.splice(index, 1)[0];
    list.splice(to, 0, item);
    return true;
  }

  function visitTreeNodes(raw, fn) {
    if (!Array.isArray(raw)) return false;
    for (let i = 0; i < raw.length; i++) {
      const n = raw[i];
      if (!n) continue;
      if (fn(n, raw, i) === true) return true;
      if (Array.isArray(n.children) && visitTreeNodes(n.children, fn)) return true;
    }
    return false;
  }

  function findTreeSiblings(raw, id) {
    const key = String(id || "");
    if (!key || !Array.isArray(raw)) return null;
    const hasParent = raw.some((n) => n && n.parent);
    const hasChildren = raw.some((n) => n && Array.isArray(n.children) && n.children.length);
    if (hasParent && !hasChildren) {
      const index = raw.findIndex((n) => n && String(n.id || n.reference || n.name || "") === key);
      if (index < 0) return null;
      const parent = raw[index].parent || null;
      const idxs = [];
      raw.forEach((n, i) => { if (n && (n.parent || null) === parent) idxs.push(i); });
      return { node: raw[index], list: raw, index: index, siblingIdxs: idxs, flat: true };
    }
    let found = null;
    visitTreeNodes(raw, (n, arr, i) => {
      if (String(n.id || n.reference || n.name || "") === key) {
        found = { node: n, list: arr, index: i, siblingIdxs: null, flat: false };
        return true;
      }
    });
    return found;
  }

  function moveTreeNode(raw, id, params) {
    const hit = findTreeSiblings(raw, id);
    if (!hit) return false;
    if (hit.flat) {
      const idxs = hit.siblingIdxs;
      const pos = idxs.indexOf(hit.index);
      if (pos < 0) return false;
      const items = idxs.map((i) => raw[i]);
      if (!moveInList(items, pos, params)) return false;
      idxs.forEach((ri, j) => { raw[ri] = items[j]; });
      return true;
    }
    return moveInList(hit.list, hit.index, params);
  }

  function normalizeSetValue(path, value) {
    if (path === "theme.surface") {
      const s = String(value == null ? "" : value).toLowerCase();
      if (s === "dark" || s === "light" || s === "ivory") return s;
      if (s === "" || s === "default") return "";
      return null;
    }
    if (path === "theme.accent" || path === "theme.titleColor") {
      if (value === "" || value == null) return "";
      return normalizeColor(value) || null;
    }
    if (path === "layout.columns") {
      const n = Number(value);
      if (!isFinite(n) || n < 1 || n > 12) return null;
      return Math.round(n);
    }
    if (path === "layout.gap") {
      const n = Number(value);
      if (!isFinite(n) || n < 0 || n > 80) return null;
      return Math.round(n);
    }
    return null;
  }

  function applySetPath(obj, relPath, value) {
    const keys = String(relPath).split(".");
    const next = JSON.parse(JSON.stringify(obj && typeof obj === "object" ? obj : {}));
    let cur = next;
    for (let i = 0; i < keys.length - 1; i++) {
      const k = keys[i];
      if (!cur[k] || typeof cur[k] !== "object" || Array.isArray(cur[k])) cur[k] = {};
      cur = cur[k];
    }
    const last = keys[keys.length - 1];
    if (value === "" || value == null) delete cur[last];
    else cur[last] = value;
    return next;
  }

  function newDeclBlock(params, part) {
    const type = String((params && params.type) || "paragraph");
    const id = newDeclId(type === "heading" ? "h" : type === "list" ? "l" : "p");
    let block;
    if (type === "heading") block = { id: id, type: "heading", text: String((params && params.text) || "") };
    else if (type === "list") block = { id: id, type: "list", items: Array.isArray(params && params.items) ? params.items : [""] };
    else block = { id: id, type: "paragraph", text: String((params && params.text) || "") };
    const edit = (params && params.edit) || docEditTemplate(part);
    if (edit) block.edit = JSON.parse(JSON.stringify(edit));
    return block;
  }

  function newDeclPart(params) {
    const type = String((params && params.type) || "text-card");
    if (type !== "text-card") return null;
    const part = {
      id: newDeclId("p"),
      type: "text-card",
      title: String((params && params.title) || "新卡片"),
      body: String((params && params.body) || "")
    };
    if (params && params.edit && typeof params.edit === "object") part.edit = JSON.parse(JSON.stringify(params.edit));
    return part;
  }

  function confirmDeclAction(btn, op) {
    const custom = btn.getAttribute("data-confirm");
    const text = custom && custom.trim()
      ? custom
      : (op === "remove-item" ? "删掉这一项？" : op === "remove-block" ? "删掉这一块？" : "删掉这部分？");
    return window.confirm(text);
  }

  function persistView(view, patch) {
    const ref = view && view.reference;
    if (!ref || !view.name) return Promise.resolve();
    const body = Object.assign({ name: view.name, reference: ref }, patch || {});
    const job = () => fetchJson(apiBase() + "/views/upsert", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }).then((data) => {
      const saved = data && data.view;
      const list = (window.DATA && window.DATA.views) || [];
      const i = list.findIndex((v) => v.reference === ref);
      ["parts", "theme", "layout", "interaction", "state"].forEach((k) => {
        if (!patch || patch[k] === undefined) return;
        const val = saved && saved[k] !== undefined ? saved[k] : patch[k];
        view[k] = val;
        if (i >= 0) list[i][k] = val;
      });
      const note = document.querySelector('.view-brick[data-ref="' + ((window.CSS && CSS.escape) ? CSS.escape(ref) : String(ref).replace(/"/g, '\\"')) + '"] .view-card-error');
      if (note) note.remove();
      return view;
    });
    declWriteChain[ref] = (declWriteChain[ref] || Promise.resolve()).then(job, job);
    return declWriteChain[ref];
  }

  function persistViewParts(view, parts) {
    return persistView(view, { parts: parts });
  }

  function redrawDeclaredSection(section, view, focusSel) {
    const tmp = document.createElement("div");
    tmp.innerHTML = renderOne(view);
    const newBody = tmp.querySelector(".view-brick-body");
    const body = section.querySelector(".view-brick-body");
    if (body && newBody) body.replaceWith(newBody);
    if (typeof syncSurface === "function") syncSurface(section, view);
    bindDeclaredEditables(section);
    enhanceDeclaredReorder(section);
    if (focusSel) {
      const el = section.querySelector(focusSel);
      if (el && el.focus) {
        el.focus();
        try {
          const range = document.createRange();
          range.selectNodeContents(el);
          range.collapse(false);
          const sel = window.getSelection();
          sel.removeAllRanges();
          sel.addRange(range);
        } catch (e) {}
      }
    }
  }

  function viewOfSection(section) {
    const ref = section && section.dataset.ref;
    return ((window.DATA && window.DATA.views) || []).find((v) => v.reference === ref) || null;
  }

  function applyDeclEdit(el) {
    if (!el || !el.isConnected) return Promise.resolve();
    const section = el.closest(".view-brick");
    const view = viewOfSection(section);
    if (!view || !declaredOn(view)) return Promise.resolve();
    let next = normalizeEditableText(el);
    const max = el.dataset.max ? Number(el.dataset.max) : null;
    if (max != null && isFinite(max) && next.length > max) next = next.slice(0, max);
    let runs = runsFromEditable(el);
    if (plainFromRuns(runs) !== next) {
      // whitespace normalization dropped leading/trailing or newlines; keep marks only if still aligned
      runs = runsFromPlain(next);
    }
    const field = el.dataset.declEdit;
    const parts = cloneParts(view);
    const adoptRuns = (prevText, prevRuns) => {
      // Blurring a still-plain DOM must not strip marks already written by apply-mark.
      if (!runsHaveMarks(runs) && runsHaveMarks(prevRuns) && String(prevText || "") === next) {
        runs = compactRuns(prevRuns);
      }
    };
    const sameField = (text, prevRuns) => String(text || "") === next && JSON.stringify(compactRuns(prevRuns || [])) === JSON.stringify(compactRuns(runs));
    const card = el.closest("[data-part-type='text-card'], [data-part-type='series-card']");
    if (card) {
      const partType = card.getAttribute("data-part-type") || "text-card";
      const part = findPartById(parts, card.dataset.partId || card.dataset.id);
      if (!part || !canEditField(partType, part, field)) return Promise.resolve();
      const prev = readField(part, field);
      adoptRuns(prev.text, prev.runs);
      if (sameField(prev.text, prev.runs)) return Promise.resolve();
      writeField(part, field, next, runs);
    } else if (el.closest(".view-tree-node")) {
      const treePart = findPartOfTypes(parts, ["tree"]);
      const nodeEl = el.closest(".view-tree-node");
      if (!treePart || !Array.isArray(treePart.nodes) || !treePart.nodes.length) return Promise.resolve();
      if (!canEditField("tree", treePart, field) && !canEditField("tree", treePart, "items[].text")) return Promise.resolve();
      const hit = findTreeSiblings(treePart.nodes, nodeEl.dataset.nodeId || nodeEl.dataset.id);
      if (!hit || String(hit.node.name || "") === next) return Promise.resolve();
      hit.node.name = next;
    } else {
      const wrap = el.closest(".view-doc-block");
      const docPart = findDocPart(parts);
      if (!wrap || !docPart) return Promise.resolve();
      const pType = docPart.type === "doc" ? "doc" : "doc-block";
      let block = wrap.dataset.blockId
        ? (docPart.blocks || []).find((b) => String(b.id || "") === wrap.dataset.blockId)
        : null;
      if (!block && !wrap.dataset.blockId) {
        if (field !== "text") return Promise.resolve();
        if (!canEditField(pType, docPart, "text", docPart) && !docEditTemplate(docPart)) return Promise.resolve();
        if (!next) return Promise.resolve();
        if (!Array.isArray(docPart.blocks)) docPart.blocks = [];
        block = newDeclBlock({ type: "paragraph" }, docPart);
        writeField(block, "text", next, runs);
        docPart.blocks.push(block);
      } else {
      if (!block) return Promise.resolve();
      if (field === "text") {
        if (!canEditField(pType, block, "text", docPart)) return Promise.resolve();
        adoptRuns(block.text, block.runs);
        if (sameField(block.text, block.runs)) return Promise.resolve();
        writeField(block, "text", next, runs);
      } else if (field === "items[].text") {
        if (!canEditField(pType, block, "items[].text", docPart)) return Promise.resolve();
        const li = el.closest("li");
        const idx = li ? Number(li.dataset.itemIndex) : -1;
        if (!block.items || idx < 0 || idx >= block.items.length) return Promise.resolve();
        const cur = block.items[idx];
        adoptRuns(itemTextOf(cur), itemRunsOf(cur));
        if (sameField(itemTextOf(cur), itemRunsOf(cur))) return Promise.resolve();
        writeItemText(block, idx, next, runs);
      } else return Promise.resolve();
      }
    }
    return persistViewParts(view, parts).catch((err) => {
      showPersistError(section, "未写回：" + (err && err.message ? err.message : String(err)));
      if (el.dataset.origHtml != null) el.innerHTML = el.dataset.origHtml;
      else if (el.dataset.orig != null) el.textContent = el.dataset.orig;
    });
  }

  function parseDeclParams(btn) {
    const raw = btn.getAttribute("data-decl-params");
    if (!raw) return {};
    try {
      const v = JSON.parse(raw);
      return v && typeof v === "object" ? v : {};
    } catch (e) {
      return {};
    }
  }

  function actionsAllow(host, op, actionId) {
    return actionsOf(host).some((a) => a.op === op && (!actionId || String(a.id) === String(actionId)));
  }

  function currentDeclSelection(section) {
    const live = offsetsInEditable(lastDeclSel && lastDeclSel.el && lastDeclSel.el.isConnected ? lastDeclSel.el : null);
    if (lastDeclSel && lastDeclSel.el && lastDeclSel.el.isConnected && section.contains(lastDeclSel.el)) {
      const off = live || { start: lastDeclSel.start, end: lastDeclSel.end };
      if (off && off.end > off.start) return { el: lastDeclSel.el, start: off.start, end: off.end };
    }
    const sel = window.getSelection && window.getSelection();
    if (!sel || sel.rangeCount === 0) return null;
    let node = sel.anchorNode;
    if (node && node.nodeType === 3) node = node.parentElement;
    const el = node && node.closest && node.closest("[data-decl-edit]");
    if (!el || !section.contains(el)) return null;
    const off = offsetsInEditable(el);
    return off ? { el: el, start: off.start, end: off.end } : null;
  }

  function applyMarkFromButton(btn, section, view) {
    const op = btn.dataset.declOp;
    if (op !== "apply-mark") return false;
    const requires = btn.getAttribute("data-requires") || "";
    const params = parseDeclParams(btn);
    if (!markIsValid(params.mark, params.value)) return true;
    const hit = currentDeclSelection(section);
    if (!hit) return true; // no selection: no-op
    if (requires === "selection" && hit.end <= hit.start) return true;
    const el = hit.el;
    const field = el.dataset.declEdit;
    const parts = cloneParts(view);
    const card = el.closest("[data-part-type='text-card'], [data-part-type='series-card']");
    const actionId = btn.dataset.declAction;
    if (card) {
      const partType = card.getAttribute("data-part-type") || "text-card";
      const part = findPartById(parts, card.dataset.partId || card.dataset.id);
      if (!part || !actionsAllow(part, "apply-mark", actionId)) return true;
      if (!canEditField(partType, part, field) && field !== "title" && field !== "body") return true;
      const prev = readField(part, field);
      const base = compactRuns(prev.runs && prev.runs.length ? prev.runs : runsFromPlain(prev.text));
      const nextRuns = applyMarkToRuns(base, hit.start, hit.end, params.mark, params.value);
      writeField(part, field, plainFromRuns(nextRuns), nextRuns);
    } else {
      const wrap = el.closest(".view-doc-block");
      const docPart = findDocPart(parts);
      if (!wrap || !docPart || !wrap.dataset.blockId) return true;
      const block = (docPart.blocks || []).find((b) => String(b.id || "") === wrap.dataset.blockId);
      if (!block) return true;
      if (!actionsAllow(block, "apply-mark", actionId) && !actionsAllow(docPart, "apply-mark", actionId)) return true;
      if (field === "text") {
        const base = compactRuns(block.runs && block.runs.length ? block.runs : runsFromPlain(block.text));
        const nextRuns = applyMarkToRuns(base, hit.start, hit.end, params.mark, params.value);
        writeField(block, "text", plainFromRuns(nextRuns), nextRuns);
      } else if (field === "items[].text") {
        const li = el.closest("li");
        const idx = li ? Number(li.dataset.itemIndex) : -1;
        if (!block.items || idx < 0 || idx >= block.items.length) return true;
        const cur = block.items[idx];
        const base = compactRuns(itemRunsOf(cur) && itemRunsOf(cur).length ? itemRunsOf(cur) : runsFromPlain(itemTextOf(cur)));
        const nextRuns = applyMarkToRuns(base, hit.start, hit.end, params.mark, params.value);
        writeItemText(block, idx, plainFromRuns(nextRuns), nextRuns);
      } else return true;
    }
    view.parts = parts;
    const list = (window.DATA && window.DATA.views) || [];
    const vi = list.findIndex((v) => v.reference === view.reference);
    if (vi >= 0) list[vi].parts = parts;
    persistViewParts(view, parts).then(() => {
      redrawDeclaredSection(section, view, null);
    }).catch((err) => {
      showPersistError(section, "未写回：" + (err && err.message ? err.message : String(err)));
    });
    return true;
  }

  function partCardOf(btn) {
    return btn.closest("[data-part-id], [data-part-type='text-card'], [data-part-type='series-card'], [data-part-type='card-slot']");
  }

  function viewAllowsAction(view, op, actionId) {
    return actionsAllow(view.interaction || {}, op, actionId);
  }

  function runDeclAction(btn) {
    const section = btn.closest(".view-brick");
    const view = viewOfSection(section);
    if (!view || !declaredOn(view)) return;
    const op = btn.dataset.declOp;
    if (!DECL_OPS[op]) return;
    if (op === "apply-mark") {
      applyMarkFromButton(btn, section, view);
      return;
    }
    const params = parseDeclParams(btn);
    const actionId = btn.dataset.declAction;
    if (op === "dispatch") {
      const text = String(params.utterance || params.text || "").trim();
      if (!text) return;
      const msg = btn.getAttribute("data-confirm") || "这句话将交给本机 harness，可能占用本机额度。确定发送？";
      if (!window.confirm(msg)) return;
      const send = window.REGISTRY && window.REGISTRY.dispatchHarness;
      if (!send) {
        showPersistError(section, "本机 harness 不可用");
        return;
      }
      send(text, params.harnessId).then((res) => {
        const note = (res && (res.message || res.status || res.jobId)) ? String(res.message || res.status || ("任务 " + res.jobId)) : "已交给本机 harness";
        showPersistError(section, note);
      }).catch((err) => {
        showPersistError(section, "未发出：" + (err && err.message ? err.message : String(err)));
      });
      return;
    }
    if (op === "call-mcp") {
      const path = MCP_HTTP[String(params.tool || "")];
      if (!path) return;
      const msg = btn.getAttribute("data-confirm") || ("调用 " + params.tool + "？");
      if (!window.confirm(msg)) return;
      const body = params.body && typeof params.body === "object" ? params.body : {};
      fetchJson(apiBase() + path, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      }).then(() => {
        showPersistError(section, "已调用 " + params.tool);
      }).catch((err) => {
        showPersistError(section, "调用失败：" + (err && err.message ? err.message : String(err)));
      });
      return;
    }
    if ((op === "remove-part" || op === "remove-block" || op === "remove-item") && !confirmDeclAction(btn, op)) return;

    const parts = cloneParts(view);
    let focusSel = "";
    let patch = { parts: parts };
    const appendWhat = op === "append" ? String(params.what || "") : "";
    const isAppendPart = op === "append-part" || (op === "append" && (appendWhat === "part" || (!appendWhat && !btn.closest(".view-doc-block") && !btn.closest(".view-tree"))));
    const isAppendBlock = op === "append-block" || (op === "append" && appendWhat === "block");

    if (op === "set") {
      const path = String(params.path || "");
      if (!SET_PATHS[path]) return;
      const value = normalizeSetValue(path, params.value);
      if (value == null && params.value !== "" && params.value !== null) return;
      const card = partCardOf(btn);
      const partId = card && (card.dataset.partId || card.dataset.id);
      const part = partId ? findPartById(parts, partId) : null;
      const allowed = (part && actionsAllow(part, "set", actionId)) || viewAllowsAction(view, "set", actionId);
      if (!allowed) return;
      if (path === "theme.titleColor") {
        if (!part) return;
        part.theme = applySetPath(part.theme || {}, "titleColor", value);
        patch = { parts: parts };
      } else if (path.indexOf("theme.") === 0) {
        patch = { theme: applySetPath(view.theme || {}, path.slice("theme.".length), value) };
      } else if (path.indexOf("layout.") === 0) {
        patch = { layout: applySetPath(view.layout || {}, path.slice("layout.".length), value) };
      } else return;
    } else if (isAppendPart) {
      if (!viewAllowsAction(view, op, actionId) && !viewAllowsAction(view, "append-part", actionId) && !viewAllowsAction(view, "append", actionId)) return;
      const part = newDeclPart(params);
      if (!part) return;
      parts.push(part);
      focusSel = '.view-card[data-part-id="' + (window.CSS && CSS.escape ? CSS.escape(part.id) : String(part.id)) + '"] [data-decl-edit]';
    } else if (op === "remove-part") {
      const card = partCardOf(btn);
      const id = card && (card.dataset.partId || card.dataset.id);
      if (!id || !removePartById(parts, id)) return;
    } else if (op === "reorder") {
      const li = btn.closest("li[data-item-index]");
      const wrap = btn.closest(".view-doc-block");
      const treeNode = btn.closest(".view-tree-node");
      const card = partCardOf(btn);
      if (li && wrap) {
        const docPart = findDocPart(parts);
        if (!docPart || !wrap.dataset.blockId) return;
        const block = (docPart.blocks || []).find((b) => String(b.id || "") === wrap.dataset.blockId);
        if (!block || !actionsAllow(block, "reorder", actionId)) return;
        if (!moveInList(block.items || [], Number(li.dataset.itemIndex), params)) return;
      } else if (wrap) {
        const docPart = findDocPart(parts);
        if (!docPart || !wrap.dataset.blockId) return;
        const blocks = docPart.blocks || [];
        const bidx = blocks.findIndex((b) => String(b.id || "") === wrap.dataset.blockId);
        if (bidx < 0) return;
        if (!actionsAllow(blocks[bidx], "reorder", actionId) && !actionsAllow(docPart, "reorder", actionId)) return;
        if (!moveInList(blocks, bidx, params)) return;
        docPart.blocks = blocks;
      } else if (treeNode) {
        const treePart = findPartOfTypes(parts, ["tree"]);
        if (!treePart || !Array.isArray(treePart.nodes) || !actionsAllow(treePart, "reorder", actionId)) return;
        if (!moveTreeNode(treePart.nodes, treeNode.dataset.nodeId || treeNode.dataset.id, params)) return;
      } else if (card) {
        const id = card.dataset.partId || card.dataset.id;
        const pidx = parts.findIndex((p) => p && String(p.id || "") === String(id));
        if (pidx < 0) return;
        if (!actionsAllow(parts[pidx], "reorder", actionId) && !viewAllowsAction(view, "reorder", actionId)) return;
        if (!moveInList(parts, pidx, params)) return;
      } else return;
    } else if (btn.closest(".view-tree")) {
      const treePart = findPartOfTypes(parts, ["tree"]);
      if (!treePart || !Array.isArray(treePart.nodes)) return;
      if (op === "append-item") {
        if (!actionsAllow(treePart, "append-item", actionId)) return;
        const id = newDeclId("n");
        treePart.nodes.push({ id: id, name: "" });
        focusSel = '.view-tree-node[data-node-id="' + (window.CSS && CSS.escape ? CSS.escape(id) : String(id)) + '"] [data-decl-edit]';
      } else if (op === "remove-item") {
        if (!actionsAllow(treePart, "remove-item", actionId)) return;
        const treeNode = btn.closest(".view-tree-node");
        if (!treeNode) return;
        const hit = findTreeSiblings(treePart.nodes, treeNode.dataset.nodeId || treeNode.dataset.id);
        if (!hit) return;
        hit.list.splice(hit.index, 1);
      } else return;
    } else {
      const wrap = btn.closest(".view-doc-block");
      const docPart = findDocPart(parts);
      if (isAppendBlock) {
        if (!docPart) return;
        const blocks = Array.isArray(docPart.blocks) ? docPart.blocks : (docPart.blocks = []);
        const allowed = actionsAllow(docPart, op, actionId) || actionsAllow(docPart, "append-block", actionId) || actionsAllow(docPart, "append", actionId)
          || (wrap && wrap.dataset.blockId && actionsAllow(blocks.find((b) => String(b.id || "") === wrap.dataset.blockId) || {}, op, actionId));
        if (!allowed && !viewAllowsAction(view, "append-block", actionId) && !viewAllowsAction(view, "append", actionId)) return;
        const nb = newDeclBlock(params, docPart);
        if (wrap && wrap.dataset.blockId) {
          const bidx = blocks.findIndex((b) => String(b.id || "") === wrap.dataset.blockId);
          if (bidx >= 0) blocks.splice(bidx + 1, 0, nb);
          else blocks.push(nb);
        } else blocks.push(nb);
        docPart.blocks = blocks;
        focusSel = '.view-doc-block[data-block-id="' + (window.CSS && CSS.escape ? CSS.escape(nb.id) : String(nb.id)) + '"] [data-decl-edit]';
      } else {
        if (!wrap || !docPart || !wrap.dataset.blockId) return;
        const blocks = docPart.blocks || [];
        const bidx = blocks.findIndex((b) => String(b.id || "") === wrap.dataset.blockId);
        if (bidx < 0) return;
        const block = blocks[bidx];
        if (op === "remove-block") {
          if (!actionsAllow(block, "remove-block", actionId) && !actionsAllow(docPart, "remove-block", actionId)) return;
          preserveDocEdit(docPart, block);
          blocks.splice(bidx, 1);
        } else if (op === "append-item") {
          if (block.type !== "list" || !actionsAllow(block, "append-item", actionId)) return;
          const items = Array.isArray(block.items) ? block.items : [];
          const asObj = items.some((it) => it && typeof it === "object");
          const text = typeof params.text === "string" ? params.text : "";
          items.push(asObj ? { id: newDeclId("i"), text: text } : text);
          block.items = items;
          if (!text) focusSel = '.view-doc-block[data-block-id="' + (window.CSS && CSS.escape ? CSS.escape(block.id) : String(block.id)) + '"] li:last-child [data-decl-edit]';
        } else if (op === "remove-item") {
          if (!actionsAllow(block, "remove-item", actionId)) return;
          const li = btn.closest("li");
          const idx = li ? Number(li.dataset.itemIndex) : -1;
          if (!block.items || idx < 0 || idx >= block.items.length) return;
          block.items.splice(idx, 1);
        } else return;
        docPart.blocks = blocks;
      }
    }
    persistView(view, patch).then(() => {
      redrawDeclaredSection(section, view, focusSel);
    }).catch((err) => {
      showPersistError(section, "未写回：" + (err && err.message ? err.message : String(err)));
    });
  }

  let lastDeclSel = null;

  function updateSelectBars(scope) {
    const root = scope && scope.querySelectorAll ? scope : document;
    const sel = window.getSelection && window.getSelection();
    let el = null;
    const live = sel && sel.rangeCount && !sel.isCollapsed;
    if (live) {
      let node = sel.anchorNode;
      if (node && node.nodeType === 3) node = node.parentElement;
      el = node && node.closest && node.closest("[data-decl-edit]");
    }
    root.querySelectorAll && root.querySelectorAll(".decl-select-bar").forEach((bar) => {
      const brick = bar.closest(".view-brick");
      bar.classList.toggle("is-visible", !!(live && el && brick && brick.contains(el)));
    });
  }

  function rememberDeclSelection(scope) {
    const sel = window.getSelection && window.getSelection();
    if (!sel || !sel.rangeCount || sel.isCollapsed) {
      updateSelectBars(scope);
      return;
    }
    let node = sel.anchorNode;
    if (node && node.nodeType === 3) node = node.parentElement;
    const el = node && node.closest && node.closest("[data-decl-edit]");
    if (!el) {
      updateSelectBars(scope);
      return;
    }
    const off = offsetsInEditable(el);
    if (off) lastDeclSel = { el: el, start: off.start, end: off.end };
    updateSelectBars(scope);
  }

  function bindDeclaredEditables(section) {
    section.querySelectorAll("[data-decl-edit]").forEach((el) => {
      if (el.dataset.declBound) return;
      el.dataset.declBound = "1";
      el.addEventListener("focus", () => {
        el.dataset.orig = el.textContent;
        el.dataset.origHtml = el.innerHTML;
      });
      el.addEventListener("paste", (e) => {
        e.preventDefault();
        const text = ((e.clipboardData || window.clipboardData).getData("text/plain") || "").replace(/\s*\n\s*/g, " ");
        if (document.execCommand) document.execCommand("insertText", false, text);
      });
    });
  }

  function enhanceDoc(root) {
    const scope = root && root.addEventListener ? root : document;
    if (scope.__declBound) {
      scope.querySelectorAll && scope.querySelectorAll(".view-brick").forEach((s) => bindDeclaredEditables(s));
      return;
    }
    scope.__declBound = true;
    scope.addEventListener("mousedown", (e) => {
      const btn = e.target.closest && e.target.closest(".decl-action");
      if (!btn || !scope.contains(btn)) return;
      e.preventDefault();
      rememberDeclSelection(scope);
    });
    scope.addEventListener("click", (e) => {
      const btn = e.target.closest && e.target.closest(".decl-action");
      if (!btn || !scope.contains(btn)) return;
      e.preventDefault();
      e.stopPropagation();
      runDeclAction(btn);
    });
    scope.addEventListener("keydown", (e) => {
      const el = e.target.closest && e.target.closest("[data-decl-edit]");
      if (!el || !scope.contains(el)) return;
      if (e.key === "Escape") {
        e.preventDefault();
        if (el.dataset.origHtml != null) el.innerHTML = el.dataset.origHtml;
        else if (el.dataset.orig != null) el.textContent = el.dataset.orig;
        el.blur();
        return;
      }
      if (e.key === "Enter") {
        const multiline = el.dataset.multiline === "1";
        const commit = el.dataset.commit || "blur";
        if (multiline && !(e.metaKey || e.ctrlKey)) return;
        if (!multiline || e.metaKey || e.ctrlKey || commit === "enter") {
          e.preventDefault();
          el.blur();
        }
      }
    });
    scope.addEventListener("focusout", (e) => {
      const el = e.target && e.target.closest && e.target.closest("[data-decl-edit]");
      if (!el || !scope.contains(el)) return;
      const to = e.relatedTarget && e.relatedTarget.closest && e.relatedTarget.closest(".decl-action");
      if (to && scope.contains(to)) return;
      applyDeclEdit(el);
    });
    document.addEventListener("selectionchange", () => rememberDeclSelection(scope));
    scope.querySelectorAll && scope.querySelectorAll(".view-brick").forEach((s) => bindDeclaredEditables(s));
  }

  function sectionByRef(root, ref) {
    if (!ref) return null;
    const safe = (window.CSS && CSS.escape) ? CSS.escape(ref) : String(ref).replace(/"/g, '\\"');
    return (root || document).querySelector('.view-brick[data-ref="' + safe + '"]');
  }

  function rerenderBrickBody(section, html) {
    const tmp = document.createElement("div");
    tmp.innerHTML = html;
    const newBody = tmp.querySelector(".view-brick-body");
    const body = section.querySelector(".view-brick-body");
    if (body && newBody) body.replaceWith(newBody);
    const newSection = tmp.querySelector(".view-brick");
    if (newSection) {
      const sv = newSection.getAttribute("data-surface");
      if (sv) section.setAttribute("data-surface", sv);
      else section.removeAttribute("data-surface");
    }
    return section;
  }

  function refreshSeriesViews(view) {
    const root = document.getElementById("views-root") || document;
    const list = [view].concat(siblingViewsBySeries(view));
    list.forEach((v) => {
      if (!v || !v.reference) return;
      const sec = sectionByRef(root, v.reference);
      if (!sec) return;
      const brick = v.brick || sec.dataset.brick;
      if (brick === "trend") {
        rerenderBrickBody(sec, renderSeriesTrend(v));
        bindTrendLegend(sec);
      } else if (brick === "table" || seriesRefsOf(v).length) {
        rerenderBrickBody(sec, renderSeriesTable(v));
      }
    });
  }

  function bindTrendLegend(section) {
    const ref = section.dataset.ref;
    const view = ((window.DATA && window.DATA.views) || []).find((v) => v.reference === ref) || {};

    section.querySelectorAll(".trend-legend-item[data-series]").forEach((item) => {
      if (item.dataset.bound) return;
      item.dataset.bound = "1";
      function toggle() {
        const seriesRef = item.dataset.series;
        if (!ref || !seriesRef) return;
        view.state = view.state || {};
        const prevByRef = {};
        const applyHidden = (v, hidden) => {
          v.state = v.state || {};
          prevByRef[v.reference] = hiddenSeriesOf(v).slice();
          v.state.hiddenSeries = hidden.slice();
        };
        const prev = hiddenSeriesOf(view).slice();
        const next = prev.slice();
        const idx = next.indexOf(seriesRef);
        if (idx >= 0) next.splice(idx, 1);
        else next.push(seriesRef);
        applyHidden(view, next);
        const siblings = siblingViewsBySeries(view);
        siblings.forEach((v) => applyHidden(v, next));
        refreshSeriesViews(view);
        const jobs = [view].concat(siblings).filter((v) => v.reference).map((v) =>
          fetchJson(apiBase() + "/views/state", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ reference: v.reference, state: { hiddenSeries: next } }),
          })
        );
        Promise.all(jobs).then(() => {
          const note = section.querySelector(".view-card-error");
          if (note) note.remove();
        }).catch((err) => {
          Object.keys(prevByRef).forEach((r) => {
            const v = ((window.DATA && window.DATA.views) || []).find((x) => x.reference === r);
            if (v) {
              v.state = v.state || {};
              v.state.hiddenSeries = prevByRef[r];
            }
          });
          refreshSeriesViews(view);
          showPersistError(section, "序列显隐未写回：" + (err && err.message ? err.message : String(err)));
        });
      }
      item.addEventListener("click", (e) => {
        e.preventDefault();
        toggle();
      });
      item.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          toggle();
        }
      });
    });
  }

  function enhanceTrend(root) {
    root.querySelectorAll(".view-brick[data-brick='trend']").forEach((section) => {
      bindTrendLegend(section);
    });
  }

  function enhanceBoard(root) {
    if (!window.Sortable) return;
    root.querySelectorAll("[data-sortable]").forEach((el) => {
      try {
        Sortable.create(el, {
          group: "view-board",
          animation: 150,
          ghostClass: "board-ghost",
          onAdd: function (evt) {
            const col = evt.to.closest(".board-col");
            const status = col && col.dataset.col;
            const item = evt.item;
            const ref = item && item.dataset.ref;
            const id = item && item.dataset.id;
            const name = item && item.dataset.name;
            if (!status || (!ref && !id && !name)) return;
            const body = { key: "status", value: status };
            if (ref) body.reference = ref;
            else if (id) body.id = id;
            else body.name = name;
            fetchJson(apiBase() + "/artifacts/attach", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify(body),
            }).then(() => {
              localSetStatus(ref, id, name, status);
              refreshColCounts(evt.to.closest(".board-grid"));
            }).catch(() => {
              if (evt.from) evt.from.appendChild(item);
              refreshColCounts((evt.from && evt.from.closest(".board-grid")) || (col && col.closest(".board-grid")));
            });
          },
        });
      } catch (e) {}
    });
  }

  function enhanceTable(root) {
    if (!window.Tabulator) return;
  }

  function currentSelection(section) {
    return Array.from(section.querySelectorAll(".view-card.is-selected[data-id]"))
      .map((el) => el.dataset.id)
      .filter(Boolean);
  }

  function applySelected(card, on) {
    card.classList.toggle("is-selected", on);
    const box = card.querySelector(".view-card-check input");
    if (box) box.checked = on;
  }

  // 同一 View 的 selection 写回串行化：上一个请求没回来时只记「脏」，回来后用最新选中再发一次，
  // 避免并发 POST 乱序把旧 selection 覆盖新 selection。
  const SELECTION_SYNC = {};
  function syncSelection(ref, readSelection, onError) {
    const st = SELECTION_SYNC[ref] || (SELECTION_SYNC[ref] = { busy: false, dirty: false });
    if (st.busy) { st.dirty = true; return; }
    st.busy = true;
    st.dirty = false;
    const selection = readSelection();
    fetchJson(apiBase() + "/views/state", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reference: ref, state: { selection } }),
    }).catch((err) => { if (onError) onError(err); })
      .then(() => {
        st.busy = false;
        if (st.dirty) syncSelection(ref, readSelection, onError);
      });
  }

  function enhanceCards(root) {
    root.querySelectorAll(".view-brick").forEach((section) => {
      const ref = section.dataset.ref;
      const view = ((window.DATA && window.DATA.views) || []).find((v) => v.reference === ref) || {};
      const interaction = view.interaction || {};
      const selectMode = interaction.select || "none";
      const clickMode = interaction.click || "none";
      const canSelect = selectMode === "multi" || selectMode === "single";

      function persist() {
        if (!ref || !canSelect) return;
        const selection = currentSelection(section);
        if (view.state) view.state.selection = selection;
        syncSelection(ref, () => currentSelection(section), (err) => {
          let note = section.querySelector(".view-card-error");
          if (!note) {
            note = document.createElement("p");
            note.className = "view-card-error";
            const body = section.querySelector(".view-brick-body");
            if (body) body.appendChild(note);
          }
          note.textContent = "选中未写回：" + (err && err.message ? err.message : String(err));
        });
      }

      function toggle(card, force) {
        if (!canSelect || !card.dataset.id) return;
        const on = force == null ? !card.classList.contains("is-selected") : !!force;
        if (selectMode === "single" && on) {
          section.querySelectorAll(".view-card.is-selected").forEach((el) => {
            if (el !== card) applySelected(el, false);
          });
        }
        applySelected(card, on);
        persist();
      }

      section.querySelectorAll(".view-card").forEach((card) => {
        const box = card.querySelector(".view-card-check input");
        if (box) {
          box.addEventListener("click", (e) => e.stopPropagation());
          box.addEventListener("change", () => toggle(card, box.checked));
        }
        card.addEventListener("click", (e) => {
          if (e.target.closest(".view-card-check, [data-decl-edit], .decl-action, .decl-actions, .decl-dock")) return;
          const href = card.dataset.href;
          const opens = clickMode === "open" && !!href;
          // 能跳转的卡：Cmd/Ctrl+点选；不能跳转的卡（如 series-card、text-card）：直接点选
          if (canSelect && card.dataset.id && (e.metaKey || e.ctrlKey || !opens)) {
            e.preventDefault();
            toggle(card);
            return;
          }
          if (opens) window.location.href = href;
        });
        card.addEventListener("keydown", (e) => {
          if (e.key === "Enter" && clickMode === "open" && card.dataset.href) {
            window.location.href = card.dataset.href;
          }
        });
      });
    });
  }

  function enhanceTree(root) {
    root.querySelectorAll(".view-tree").forEach((tree) => {
      const section = tree.closest(".view-brick");
      if (!section || section.dataset.treeBound) return;
      section.dataset.treeBound = "1";
      const ref = section.dataset.ref;
      const view = ((window.DATA && window.DATA.views) || []).find((v) => v.reference === ref) || {};
      const interaction = view.interaction || {};
      const selectMode = interaction.select || "none";
      const clickMode = interaction.click || "none";
      const canSelect = selectMode === "multi" || selectMode === "single";

      function persist() {
        if (!ref || !canSelect) return;
        const readSel = () => Array.from(section.querySelectorAll(".view-tree-node.is-selected"))
          .map((n) => n.dataset.id).filter(Boolean);
        if (view.state) view.state.selection = readSel();
        syncSelection(ref, readSel, (err) => {
          let note = section.querySelector(".view-card-error");
          if (!note) {
            note = document.createElement("p");
            note.className = "view-card-error";
            const body = section.querySelector(".view-brick-body");
            if (body) body.appendChild(note);
          }
          note.textContent = "选中未写回：" + (err && err.message ? err.message : String(err));
        });
      }

      function persistExpanded() {
        if (!ref) return;
        const expanded = Array.from(section.querySelectorAll(".view-tree-node.has-kids"))
          .filter((n) => !n.classList.contains("is-collapsed"))
          .map((n) => n.dataset.id)
          .filter(Boolean);
        if (view.state) view.state.expanded = expanded;
        fetchJson(apiBase() + "/views/state", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ reference: ref, state: { expanded } }),
        }).catch((err) => {
          let note = section.querySelector(".view-card-error");
          if (!note) {
            note = document.createElement("p");
            note.className = "view-card-error";
            const body = section.querySelector(".view-brick-body");
            if (body) body.appendChild(note);
          }
          note.textContent = "展开状态未写回：" + (err && err.message ? err.message : String(err));
        });
      }

      section.querySelectorAll(".view-tree-toggle").forEach((btn) => {
        if (btn.tagName !== "BUTTON") return;
        btn.addEventListener("click", (e) => {
          e.preventDefault();
          e.stopPropagation();
          const node = btn.closest(".view-tree-node");
          if (!node) return;
          const open = btn.getAttribute("aria-expanded") !== "false";
          btn.setAttribute("aria-expanded", open ? "false" : "true");
          btn.textContent = open ? "▸" : "▾";
          node.classList.toggle("is-collapsed", open);
          persistExpanded();
        });
      });

      section.querySelectorAll(".view-tree-row").forEach((row) => {
        row.addEventListener("click", (e) => {
          if (e.target.closest(".view-tree-toggle")) return;
          const node = row.closest(".view-tree-node");
          if (!node) return;
          const href = node.dataset.href;
          if (canSelect && (e.metaKey || e.ctrlKey || !href)) {
            e.preventDefault();
            const on = !node.classList.contains("is-selected");
            if (selectMode === "single" && on) {
              section.querySelectorAll(".view-tree-node.is-selected").forEach((n) => {
                if (n !== node) n.classList.remove("is-selected");
              });
            }
            node.classList.toggle("is-selected", on);
            persist();
            if (!href || e.metaKey || e.ctrlKey) return;
          }
          if (clickMode === "open" && href) {
            if (href.charAt(0) === "#") {
              window.location.hash = href;
              const target = document.getElementById(href.slice(1));
              if (target && target.scrollIntoView) target.scrollIntoView({ block: "center" });
            } else {
              window.location.href = href;
            }
          }
        });
      });
    });
  }

  function enhanceSchedule(root) {
    root.querySelectorAll(".tl-seg[data-href], .parallel-lane[data-href], .tl-undated-chip[data-href]").forEach((el) => {
      if (el.dataset.bound) return;
      el.dataset.bound = "1";
      el.addEventListener("click", (e) => {
        const href = el.getAttribute("href") || el.dataset.href;
        if (!href || href.charAt(0) !== "#") return;
        const target = document.getElementById(href.slice(1));
        if (target && target.scrollIntoView) {
          e.preventDefault();
          window.location.hash = href;
          target.scrollIntoView({ block: "center" });
        }
      });
    });
  }

  async function loadViewContext() {
    const views = await fetchViews();
    let seriesList = [];
    try {
      const seriesData = await fetchJson(apiBase() + "/series");
      seriesList = seriesData.series || [];
    } catch (err) {
      seriesList = [];
    }
    let platformClasses = [];
    try {
      const classData = await fetchJson(apiBase() + "/classes");
      platformClasses = classData.items || (classData.classes || []).map((n) => ({ id: n, name: n }));
    } catch (err) {
      platformClasses = [];
    }
    window.DATA = window.DATA || {};
    window.DATA.views = views;
    window.DATA.platformClasses = platformClasses;
    window.DATA.series = seriesList;
    return views;
  }

  // 已有 View 的渲染＋页内写回（看板拖拽、可声明交互、选择、树展开、图例）挂到 root 上
  function enhanceDeclaredReorder(root) {
    if (!window.Sortable || !root) return;
    const sections = root.classList && root.classList.contains("view-brick")
      ? [root]
      : Array.from(root.querySelectorAll ? root.querySelectorAll(".view-brick") : []);
    sections.forEach((section) => {
      const view = viewOfSection(section);
      if (!declaredOn(view)) return;
      const parts = view.parts || [];
      const docPart = findDocPart(parts);
      const hasOp = (host, op) => actionsOf(host).some((a) => a.op === op);
      const partReorder = parts.some((p) => hasOp(p, "reorder")) || hasOp(view.interaction || {}, "reorder");
      const blockReorder = !!(docPart && (hasOp(docPart, "reorder") || (docPart.blocks || []).some((b) => hasOp(b, "reorder"))));
      const fail = (err) => showPersistError(section, "重排未写回：" + (err && err.message ? err.message : String(err)));

      const grid = section.querySelector(".view-card-grid");
      if (grid && partReorder && !grid.dataset.declSort) {
        grid.dataset.declSort = "1";
        Sortable.create(grid, {
          animation: 150,
          draggable: ".view-card[data-part-id]",
          filter: ".decl-action, .decl-actions, [data-decl-edit], .decl-dock",
          preventOnFilter: false,
          onEnd: function () {
            const nextParts = cloneParts(view);
            const ids = Array.from(grid.querySelectorAll(".view-card[data-part-id]")).map((el) => el.dataset.partId);
            const byId = {};
            nextParts.forEach((p) => { if (p && p.id != null) byId[String(p.id)] = p; });
            const unused = nextParts.filter((p) => !p || p.id == null || ids.indexOf(String(p.id)) < 0);
            const ordered = ids.map((id) => byId[id]).filter(Boolean).concat(unused);
            persistViewParts(view, ordered).then(() => redrawDeclaredSection(section, view, null)).catch(fail);
          }
        });
      }
      const doc = section.querySelector(".view-doc");
      if (doc && blockReorder && !doc.dataset.declSort) {
        doc.dataset.declSort = "1";
        Sortable.create(doc, {
          animation: 150,
          draggable: ".view-doc-block[data-block-id]",
          filter: ".decl-action, .decl-actions, [data-decl-edit], .decl-dock, .decl-sticky-bar, .decl-select-bar",
          preventOnFilter: false,
          onEnd: function () {
            const nextParts = cloneParts(view);
            const dp = findDocPart(nextParts);
            if (!dp) return;
            const ids = Array.from(doc.querySelectorAll(":scope > .view-doc-block[data-block-id]")).map((el) => el.dataset.blockId);
            const byId = {};
            (dp.blocks || []).forEach((b) => { if (b && b.id != null) byId[String(b.id)] = b; });
            const leftover = (dp.blocks || []).filter((b) => !b || b.id == null || ids.indexOf(String(b.id)) < 0);
            dp.blocks = ids.map((id) => byId[id]).filter(Boolean).concat(leftover);
            persistViewParts(view, nextParts).then(() => redrawDeclaredSection(section, view, null)).catch(fail);
          }
        });
      }
      section.querySelectorAll(".view-doc-list").forEach((ul) => {
        if (ul.dataset.declSort) return;
        const wrap = ul.closest(".view-doc-block");
        if (!wrap || !docPart) return;
        const block = (docPart.blocks || []).find((b) => String(b.id || "") === wrap.dataset.blockId);
        if (!block || !hasOp(block, "reorder")) return;
        ul.dataset.declSort = "1";
        Sortable.create(ul, {
          animation: 150,
          draggable: "li",
          filter: ".decl-action, .decl-actions, [data-decl-edit]",
          preventOnFilter: false,
          onEnd: function () {
            const nextParts = cloneParts(view);
            const dp = findDocPart(nextParts);
            const b = dp && (dp.blocks || []).find((x) => String(x.id || "") === wrap.dataset.blockId);
            if (!b || !Array.isArray(b.items)) return;
            const idxs = Array.from(ul.querySelectorAll(":scope > li")).map((li) => Number(li.dataset.itemIndex));
            if (idxs.some((n) => !isFinite(n) || n < 0 || n >= b.items.length)) return;
            b.items = idxs.map((i) => b.items[i]);
            persistViewParts(view, nextParts).then(() => redrawDeclaredSection(section, view, null)).catch(fail);
          }
        });
      });
    });
  }

  function enhanceAll(root) {
    enhanceBoard(root);
    enhanceTable(root);
    enhanceCards(root);
    enhanceTree(root);
    enhanceDoc(root);
    enhanceDeclaredReorder(root);
    enhanceTrend(root);
    enhanceSchedule(root);
    root.querySelectorAll(".signal-state-chip").forEach((btn) => {
      btn.addEventListener("click", () => {
        root.querySelectorAll(".signal-state-chip").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
      });
    });
  }

  // 业务页（canvas）用：只渲染 refs 指定的 View，仍然走同一套写回
  async function mountViewRefs(root, refs) {
    await loadViewContext();
    const all = window.DATA.views || [];
    const html = (refs || []).map((ref) => {
      const v = all.find((x) => x.reference === ref || x.id === ref || x.name === ref);
      return v ? renderOne(v)
        : `<section class="card view-brick"><p class="muted">找不到 View：${esc(ref)}</p></section>`;
    });
    root.innerHTML = html.join("");
    enhanceAll(root);
    return { ok: true, count: html.length };
  }

  async function mountViews(rootId) {
    const root = document.getElementById(rootId || "views-root");
    if (!root) return { ok: false, reason: "no-root" };
    try {
      const views = await loadViewContext();
      if (!views.length) {
        root.innerHTML = "";
        root.hidden = true;
        return { ok: true, count: 0, fallback: true };
      }
      root.hidden = false;
      root.innerHTML = `<div class="section-head"><h2>动态积木</h2>
        <span class="muted small">${views.length} 个 View</span></div>` +
        views.map(renderOne).join("");
      enhanceAll(root);
      return { ok: true, count: views.length };
    } catch (e) {
      root.hidden = false;
      root.innerHTML = `<section class="card"><p class="muted">Views 加载失败：${esc(e.message || e)}</p></section>`;
      return { ok: false, error: String(e && e.message || e) };
    }
  }

  const api = {
    mountViews,
    mountViewRefs,
    fetchViews,
    renderOne,
    renderTimeline,
    renderParallel,
    groupSeriesByUnit,
    splitByMagnitude,
    groupTrendSeries,
    MAGNITUDE_SPLIT_RATIO,
    NARROW_SEG_PCT,
    hiddenSeriesOf,
    effectiveHiddenSeries,
    sameSeriesRefs,
    surfaceOf,
  };
  if (typeof window !== "undefined") window.VIEWS = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})();

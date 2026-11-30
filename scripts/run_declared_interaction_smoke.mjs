#!/usr/bin/env node
/**
 * Developer-side smoke for declared-interaction primitives.
 * Uses an isolated store only. Never points at a live/default store.
 *
 * Needs puppeteer-core: `npm install puppeteer-core` (resolved from normal
 * node_modules lookup), or set PUPPETEER_MODULE to its path.
 * Chrome binary: $CHROME_PATH (default /usr/bin/google-chrome-stable).
 */
import { createRequire } from "module";
import { spawn } from "child_process";
import fs from "fs";
import http from "http";
import os from "os";
import path from "path";
import { fileURLToPath } from "url";

const require = createRequire(import.meta.url);
const puppeteer = require(process.env.PUPPETEER_MODULE || "puppeteer-core");

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const UI_ROOT = path.join(ROOT, "ui");
const API_PORT = Number(process.env.DECL_SMOKE_API_PORT || 18770);
const UI_PORT = Number(process.env.DECL_SMOKE_UI_PORT || 18766);
const API = `http://127.0.0.1:${API_PORT}`;
const UI = `http://127.0.0.1:${UI_PORT}`;

const LIVE_HINTS = [
  "/.artifact-platform/",
  "platform.json",
];

function isLivePath(p) {
  const s = path.resolve(p);
  return LIVE_HINTS.some((h) => s.includes(h));
}

function api(method, pathname, body) {
  const data = body != null ? Buffer.from(JSON.stringify(body)) : null;
  return new Promise((resolve, reject) => {
    const req = http.request({
      hostname: "127.0.0.1",
      port: API_PORT,
      path: pathname,
      method,
      headers: data ? { "Content-Type": "application/json", "Content-Length": data.length } : {},
    }, (res) => {
      let buf = "";
      res.on("data", (c) => (buf += c));
      res.on("end", () => {
        let json = null;
        try { json = buf ? JSON.parse(buf) : null; } catch { json = { raw: buf.slice(0, 400) }; }
        resolve({ status: res.statusCode, json, raw: buf });
      });
    });
    req.on("error", reject);
    req.setTimeout(8000, () => req.destroy(new Error("timeout " + method + " " + pathname)));
    if (data) req.write(data);
    req.end();
  });
}

function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

async function waitHealth(storePath, tries = 40) {
  for (let i = 0; i < tries; i++) {
    try {
      const r = await api("GET", "/health");
      if (r.json && r.json.ok) {
        const got = r.json.store;
        if (path.resolve(got) !== path.resolve(storePath)) {
          throw new Error("health store is " + got + ", expected " + storePath);
        }
        return r.json;
      }
    } catch (e) {
      if (String(e.message || e).startsWith("health store")) throw e;
    }
    await sleep(150);
  }
  throw new Error("API did not come up on " + API);
}

function spawnLogged(cmd, args, env, logFile) {
  const fd = fs.openSync(logFile, "w");
  const child = spawn(cmd, args, { env: { ...process.env, ...env }, stdio: ["ignore", fd, fd] });
  child._logFd = fd;
  return child;
}

async function upsertView(body) {
  const r = await api("POST", "/views/upsert", body);
  if (r.status >= 400 || (r.json && r.json.ok === false)) {
    throw new Error("upsert_view " + body.reference + ": " + (r.json && r.json.error || r.status));
  }
  return r.json.view;
}

async function getView(ref) {
  const r = await api("GET", "/views");
  const views = (r.json && r.json.views) || [];
  return views.find((v) => v.reference === ref) || null;
}

async function getArtifact(ref) {
  const r = await api("GET", "/artifacts");
  const arts = (r.json && r.json.artifacts) || [];
  return arts.find((a) => a.reference === ref || a.name === ref) || null;
}

const TEXT_EDIT = { fields: ["title", "body"], commit: "blur", multiline: true };
const DOC_EDIT = { fields: ["text"], commit: "blur", multiline: true };

async function seed() {
  await api("POST", "/artifacts/upsert", {
    name: "槽里的对象",
    reference: "artifact://smoke-slot-item",
    kind: "object",
  }).catch(() => api("POST", "/artifacts", {
    name: "槽里的对象",
    reference: "artifact://smoke-slot-item",
  }));

  await api("POST", "/series/upsert", {
    name: "烟测序列",
    reference: "series://smoke-a",
    unit: "次",
    points: [{ t: "2026-01", v: 3 }, { t: "2026-02", v: 5 }],
  });

  await upsertView({
    name: "无按钮文档",
    reference: "view://smoke-write-only",
    brick: "doc",
    interaction: { declared: "on" },
    parts: [{
      id: "doc",
      type: "doc-block",
      edit: DOC_EDIT,
      blocks: [{ id: "p-1", type: "paragraph", text: "点这里改字。" }],
    }],
  });

  await upsertView({
    name: "删空仍可写",
    reference: "view://smoke-empty",
    brick: "doc",
    interaction: { declared: "on" },
    parts: [{
      id: "doc",
      type: "doc-block",
      edit: DOC_EDIT,
      blocks: [
        { id: "p-1", type: "paragraph", text: "第一段", edit: DOC_EDIT, actions: [{ id: "rm", label: "删掉这段", op: "remove-block", show: "always" }] },
        { id: "p-2", type: "paragraph", text: "第二段", edit: DOC_EDIT, actions: [{ id: "rm", label: "删掉这段", op: "remove-block", show: "always" }] },
      ],
    }],
  });

  await upsertView({
    name: "未打开声明",
    reference: "view://smoke-declared-off",
    brick: "doc",
    interaction: { declared: "off" },
    parts: [{
      id: "doc",
      type: "doc-block",
      edit: DOC_EDIT,
      actions: [{ id: "boom", label: "不该出现", op: "remove-block", show: "always" }],
      blocks: [{ id: "p-1", type: "paragraph", text: "这段只是展示。", edit: DOC_EDIT }],
    }],
  });

  await upsertView({
    name: "文字卡",
    reference: "view://smoke-text-card",
    brick: "canvas",
    layout: { columns: 1 },
    interaction: { declared: "on" },
    parts: [{
      id: "note",
      type: "text-card",
      title: "原标题",
      body: "原正文",
      edit: TEXT_EDIT,
    }],
  });

  await upsertView({
    name: "序列卡设色",
    reference: "view://smoke-series-set",
    brick: "canvas",
    layout: { columns: 1 },
    interaction: { declared: "on" },
    parts: [{
      id: "chart",
      type: "series-card",
      seriesRef: "series://smoke-a",
      actions: [{ id: "blue", label: "标题变蓝", op: "set", params: { path: "theme.titleColor", value: "#0a84ff" }, show: "always" }],
    }],
  });

  await upsertView({
    name: "选区斜体",
    reference: "view://smoke-italic",
    brick: "doc",
    interaction: { declared: "on" },
    parts: [{
      id: "doc",
      type: "doc-block",
      edit: DOC_EDIT,
      actions: [{ id: "italic", label: "斜体", op: "apply-mark", params: { mark: "italic" }, show: "sticky", requires: "selection" }],
      blocks: [{ id: "p-1", type: "paragraph", text: "选中这些字做斜体", edit: DOC_EDIT }],
    }],
  });

  await upsertView({
    name: "树节点",
    reference: "view://smoke-tree",
    brick: "tree",
    interaction: { declared: "on" },
    parts: [{
      id: "tree",
      type: "tree",
      edit: { fields: ["items[].text"], commit: "blur" },
      nodes: [{ id: "n-1", name: "原节点" }, { id: "n-2", name: "旁支" }],
    }],
  });

  await upsertView({
    name: "换表面",
    reference: "view://smoke-surface",
    brick: "canvas",
    layout: { columns: 1 },
    interaction: {
      declared: "on",
      actions: [{ id: "ivory", label: "换成米白底", op: "set", params: { path: "theme.surface", value: "ivory" }, show: "always" }],
    },
    parts: [{ id: "note", type: "text-card", title: "表面样例", body: "点按钮换这块 View 的底。" }],
  });

  await upsertView({
    name: "追加文字卡",
    reference: "view://smoke-append-part",
    brick: "canvas",
    layout: { columns: 2 },
    interaction: {
      declared: "on",
      actions: [{
        id: "add",
        label: "加一张文字卡",
        op: "append-part",
        params: { type: "text-card", title: "新卡片", body: "", edit: TEXT_EDIT },
        show: "always",
      }],
    },
    parts: [{ id: "keep", type: "text-card", title: "原卡", body: "留下" }],
  });

  await upsertView({
    name: "段重排",
    reference: "view://smoke-reorder",
    brick: "doc",
    interaction: { declared: "on" },
    parts: [{
      id: "doc",
      type: "doc-block",
      edit: DOC_EDIT,
      blocks: [
        { id: "p-a", type: "paragraph", text: "甲段", actions: [{ id: "down", label: "下移", op: "reorder", params: { dir: "down" }, show: "always" }] },
        { id: "p-b", type: "paragraph", text: "乙段" },
      ],
    }],
  });

  await upsertView({
    name: "未知声明",
    reference: "view://smoke-unknown",
    brick: "doc",
    interaction: { declared: "on" },
    parts: [{
      id: "doc",
      type: "doc-block",
      edit: { fields: ["html", "text"], commit: "blur" },
      actions: [{ id: "magic", label: "魔法涂色", op: "paint-magic", show: "always" }],
      blocks: [{ id: "p-1", type: "paragraph", text: "正文应还在。" }],
    }],
  });

  await upsertView({
    name: "对象卡槽边界",
    reference: "view://smoke-card-slot",
    brick: "canvas",
    layout: { columns: 1 },
    interaction: { declared: "on" },
    bind: { refs: ["artifact://smoke-slot-item"] },
    parts: [{
      id: "slot",
      type: "card-slot",
      ref: "artifact://smoke-slot-item",
      slots: { title: "name", body: "reference" },
      edit: { fields: ["title"], commit: "blur" },
    }],
  });
}

function writeLog(page, sink) {
  page.on("request", (req) => {
    const url = req.url();
    if (url.includes(":" + API_PORT + "/")) {
      sink.push({ method: req.method(), url, post: req.postData() || "" });
    }
  });
}

async function openPanel(page) {
  await page.goto(`${UI}/index.html?v=2026111215#views-root`, { waitUntil: "networkidle0", timeout: 20000 });
  await page.waitForSelector(".view-brick", { timeout: 15000 });
  await sleep(200);
}

async function brick(page, ref) {
  const el = await page.$(`.view-brick[data-ref="${ref}"]`);
  if (!el) throw new Error("missing brick " + ref);
  await el.evaluate((n) => n.scrollIntoView({ block: "center" }));
  return el;
}

async function inspect(page, ref) {
  return page.evaluate((ref) => {
    const root = document.querySelector(`.view-brick[data-ref="${ref}"]`);
    if (!root) return null;
    return {
      text: (root.innerText || "").trim(),
      surface: root.getAttribute("data-surface") || "",
      editables: [...root.querySelectorAll("[data-decl-edit]")].map((el) => ({
        field: el.getAttribute("data-decl-edit"),
        text: (el.innerText || "").trim(),
        ce: el.getAttribute("contenteditable"),
      })),
      actions: [...root.querySelectorAll(".decl-action")].map((b) => ({
        id: b.getAttribute("data-decl-action"),
        op: b.getAttribute("data-decl-op"),
        label: (b.innerText || "").trim(),
      })),
    };
  }, ref);
}

async function typeInto(page, ref, field, text) {
  const clicked = await page.evaluate((ref, field) => {
    const root = document.querySelector(`.view-brick[data-ref="${ref}"]`);
    const el = root && root.querySelector(`[data-decl-edit="${field}"]`);
    if (!el) return false;
    el.focus();
    const range = document.createRange();
    range.selectNodeContents(el);
    const sel = window.getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
    return true;
  }, ref, field);
  if (!clicked) throw new Error("no editable " + field + " in " + ref);
  await page.keyboard.press("Backspace");
  await page.keyboard.type(text, { delay: 15 });
  await page.evaluate((ref, field) => {
    const root = document.querySelector(`.view-brick[data-ref="${ref}"]`);
    const el = root && root.querySelector(`[data-decl-edit="${field}"]`);
    if (el) el.blur();
  }, ref, field);
  await sleep(500);
}

async function clickAction(page, ref, label) {
  const ok = await page.evaluate((ref, label) => {
    const root = document.querySelector(`.view-brick[data-ref="${ref}"]`);
    const btn = [...(root ? root.querySelectorAll(".decl-action") : [])].find((b) => (b.innerText || "").trim() === label);
    if (!btn) return false;
    btn.dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true }));
    btn.click();
    return true;
  }, ref, label);
  if (!ok) throw new Error("no button 「" + label + "」 in " + ref);
  await sleep(500);
}

const results = [];
function record(id, ok, detail) {
  results.push({ id, ok, detail: String(detail || "") });
  console.log((ok ? "PASS " : "FAIL ") + id + (detail ? " — " + detail : ""));
}

async function main() {
  const work = fs.mkdtempSync(path.join(os.tmpdir(), "decl-smoke-"));
  const store = path.join(work, "store.json");
  if (isLivePath(store)) throw new Error("refusing live store path " + store);
  fs.writeFileSync(store, JSON.stringify({ version: 1, artifacts: [], views: [], series: [], pages: [] }, null, 2));

  let apiProc, uiProc, browser;
  const net = [];
  try {
    apiProc = spawnLogged("python3", [path.join(ROOT, "server.py")], {
      ARTIFACT_STORE: store,
      ARTIFACT_API_PORT: String(API_PORT),
    }, path.join(work, "api.log"));
    const uiLog = fs.openSync(path.join(work, "ui.log"), "w");
    uiProc = spawn("python3", ["-m", "http.server", String(UI_PORT), "--bind", "127.0.0.1"], {
      cwd: UI_ROOT,
      stdio: ["ignore", uiLog, uiLog],
    });

    await waitHealth(store);
    await seed();

    browser = await puppeteer.launch({
      executablePath: process.env.CHROME_PATH || "/usr/bin/google-chrome-stable",
      headless: "new",
      args: ["--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage"],
    });
    const page = await browser.newPage();
    await page.evaluateOnNewDocument((api) => { window.ARTIFACT_API = api; }, API);
    page.on("dialog", async (d) => { await d.accept(); });
    writeLog(page, net);
    await openPanel(page);

    // S-01
    try {
      const a = await inspect(page, "view://smoke-write-only");
      if (!a) throw new Error("brick missing");
      if (a.actions.length) throw new Error("unexpected buttons: " + a.actions.map((x) => x.label).join(","));
      if (!a.editables.length) throw new Error("no editable surface");
      await typeInto(page, "view://smoke-write-only", "text", "只靠改字，没有按钮");
      const saved = await getView("view://smoke-write-only");
      const text = ((((saved.parts || [])[0] || {}).blocks || [])[0] || {}).text || "";
      if (!text.includes("只靠改字，没有按钮")) throw new Error("not persisted: " + text);
      record("S-01", true, "no buttons; text persisted");
    } catch (e) { record("S-01", false, e.message || e); }

    // S-02
    try {
      // two deletes
      const before = await inspect(page, "view://smoke-empty");
      if (!before.actions.some((b) => b.label === "删掉这段")) throw new Error("missing remove");
      await clickAction(page, "view://smoke-empty", "删掉这段");
      await sleep(300);
      await clickAction(page, "view://smoke-empty", "删掉这段");
      await sleep(400);
      const mid = await inspect(page, "view://smoke-empty");
      if (!mid.editables.length) throw new Error("after deleting both blocks, no writable surface");
      if (mid.actions.some((b) => b.label === "加一段") && mid.editables.length === 0) {
        throw new Error("writable only via 加一段");
      }
      await typeInto(page, "view://smoke-empty", "text", "删光之后还能写");
      const saved = await getView("view://smoke-empty");
      const blocks = ((saved.parts || [])[0] || {}).blocks || [];
      const joined = blocks.map((b) => b.text || "").join("\n");
      if (!joined.includes("删光之后还能写")) throw new Error("not persisted: " + JSON.stringify(blocks));
      record("S-02", true, "empty doc stayed writable without 加一段");
    } catch (e) { record("S-02", false, e.message || e); }

    // S-03
    try {
      const a = await inspect(page, "view://smoke-declared-off");
      if (!a) throw new Error("brick missing");
      if (a.editables.length) throw new Error("editables shown while declared=off");
      if (a.actions.length) throw new Error("actions shown while declared=off: " + a.actions.map((x) => x.label).join(","));
      if (!a.text.includes("这段只是展示")) throw new Error("body missing");
      record("S-03", true, "declared off has no chrome");
    } catch (e) { record("S-03", false, e.message || e); }

    // S-04
    try {
      const a = await inspect(page, "view://smoke-text-card");
      if (a.editables.length < 2) throw new Error("expected title+body, got " + JSON.stringify(a.editables));
      await typeInto(page, "view://smoke-text-card", "title", "新标题");
      await typeInto(page, "view://smoke-text-card", "body", "新正文");
      const saved = await getView("view://smoke-text-card");
      const part = (saved.parts || [])[0] || {};
      if (part.title !== "新标题" || part.body !== "新正文") throw new Error(JSON.stringify(part));
      record("S-04", true, "text-card title/body persisted");
    } catch (e) { record("S-04", false, e.message || e); }

    // S-05
    try {
      await clickAction(page, "view://smoke-series-set", "标题变蓝");
      const saved = await getView("view://smoke-series-set");
      const color = ((((saved.parts || [])[0] || {}).theme) || {}).titleColor;
      if (color !== "#0a84ff") throw new Error("titleColor=" + color);
      record("S-05", true, "series-card titleColor set");
    } catch (e) { record("S-05", false, e.message || e); }

    // S-06
    try {
      await page.evaluate(() => {
        const root = document.querySelector('.view-brick[data-ref="view://smoke-italic"]');
        const el = root && root.querySelector("[data-decl-edit='text']");
        if (!el) return;
        el.focus();
        const range = document.createRange();
        range.selectNodeContents(el);
        const sel = window.getSelection();
        sel.removeAllRanges();
        sel.addRange(range);
      });
      await sleep(100);
      await clickAction(page, "view://smoke-italic", "斜体");
      const saved = await getView("view://smoke-italic");
      const block = ((((saved.parts || [])[0] || {}).blocks) || [])[0] || {};
      const runs = block.runs || [];
      const hasItalic = runs.some((r) => r && r.marks && r.marks.italic);
      if (!hasItalic) throw new Error("runs missing italic: " + JSON.stringify(block));
      if (/<i|<em|style=/.test(block.text || "")) throw new Error("raw html leaked into text");
      record("S-06", true, "italic stored in runs, not html text");
    } catch (e) { record("S-06", false, e.message || e); }

    // S-07
    try {
      const a = await inspect(page, "view://smoke-tree");
      if (!a.editables.length) throw new Error("tree not editable");
      await typeInto(page, "view://smoke-tree", "items[].text", "改过的节点");
      const saved = await getView("view://smoke-tree");
      const nodes = ((saved.parts || [])[0] || {}).nodes || [];
      if (!nodes.some((n) => n.name === "改过的节点")) throw new Error(JSON.stringify(nodes));
      record("S-07", true, "tree node name persisted");
    } catch (e) { record("S-07", false, e.message || e); }

    // S-08
    try {
      await clickAction(page, "view://smoke-surface", "换成米白底");
      const saved = await getView("view://smoke-surface");
      const surface = (saved.theme || {}).surface;
      if (surface !== "ivory") throw new Error("theme.surface=" + surface);
      const after = await inspect(page, "view://smoke-surface");
      if (after.surface !== "ivory") throw new Error("dom data-surface=" + after.surface);
      record("S-08", true, "view theme.surface=ivory");
    } catch (e) { record("S-08", false, e.message || e); }

    // S-09
    try {
      const before = ((await getView("view://smoke-append-part")).parts || []).length;
      await clickAction(page, "view://smoke-append-part", "加一张文字卡");
      const saved = await getView("view://smoke-append-part");
      const parts = saved.parts || [];
      if (parts.length !== before + 1) throw new Error("parts=" + parts.length);
      const added = parts.find((p) => p.id !== "keep");
      if (!added || added.type !== "text-card") throw new Error(JSON.stringify(parts));
      if (!added.edit || !(added.edit.fields || []).includes("title")) throw new Error("new card missing edit");
      const after = await inspect(page, "view://smoke-append-part");
      const newEdit = after.editables.filter((e) => e.field === "title" || e.field === "body");
      if (newEdit.length < 2) throw new Error("new card not writable in ui");
      record("S-09", true, "append-part added a writable text-card");
    } catch (e) { record("S-09", false, e.message || e); }

    // S-10
    try {
      await clickAction(page, "view://smoke-reorder", "下移");
      const saved = await getView("view://smoke-reorder");
      const ids = ((((saved.parts || [])[0] || {}).blocks) || []).map((b) => b.id);
      if (ids[0] !== "p-b" || ids[1] !== "p-a") throw new Error("order=" + ids.join(","));
      record("S-10", true, "blocks reordered to 乙, 甲");
    } catch (e) { record("S-10", false, e.message || e); }

    // S-11
    try {
      const a = await inspect(page, "view://smoke-unknown");
      if (!a.text.includes("正文应还在")) throw new Error("body missing");
      if (a.actions.some((b) => b.label === "魔法涂色" || b.op === "paint-magic")) throw new Error("unknown op rendered");
      // field "html" is not in allow list; "text" is. Block has no edit of its own; part edit includes html+text.
      // text should still be editable because "text" is known; html should not create a special html editor.
      const htmlField = a.editables.some((e) => e.field === "html");
      if (htmlField) throw new Error("unknown field html became editable");
      record("S-11", true, "unknown op/field ignored; body still renders");
    } catch (e) { record("S-11", false, e.message || e); }

    // S-12
    try {
      const before = await getArtifact("artifact://smoke-slot-item");
      const a = await inspect(page, "view://smoke-card-slot");
      const slotEdit = a.editables.length;
      if (slotEdit) throw new Error("card-slot unexpectedly editable: " + JSON.stringify(a.editables));
      const after = await getArtifact("artifact://smoke-slot-item");
      if ((after && after.name) !== (before && before.name)) throw new Error("artifact name changed");
      record("S-12", true, "card-slot did not write artifact fields");
    } catch (e) { record("S-12", false, e.message || e); }

    // S-13
    try {
      const put = await api("PUT", "/views", { reference: "view://smoke-write-only", parts: [] });
      if (put.status !== 501 && put.status !== 404 && put.status !== 405) {
        throw new Error("PUT /views unexpectedly " + put.status + " " + (put.raw || "").slice(0, 120));
      }
      const upserts = net.filter((x) => x.method === "POST" && /\/views\/upsert\b/.test(x.url));
      const puts = net.filter((x) => x.method === "PUT" && /\/views\b/.test(x.url));
      if (!upserts.length) throw new Error("no POST /views/upsert observed from the panel");
      if (puts.length) throw new Error("panel issued PUT /views");
      record("S-13", true, "writeback is POST /views/upsert; PUT /views is " + put.status);
    } catch (e) { record("S-13", false, e.message || e); }

  } finally {
    try { if (browser) await browser.close(); } catch {}
    try { if (apiProc) apiProc.kill(); } catch {}
    try { if (uiProc) uiProc.kill(); } catch {}
    const out = path.join(work, "results.json");
    const passed = results.filter((r) => r.ok).length;
    const failed = results.filter((r) => !r.ok).length;
    fs.writeFileSync(out, JSON.stringify({ work, store, passed, failed, results }, null, 2));
    console.log("\n" + passed + " passed, " + failed + " failed");
    console.log("results: " + out);
    process.exitCode = failed ? 1 : 0;
  }
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});

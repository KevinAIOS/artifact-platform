# Artifact 原型底层开源组件调研

调研时间：2026-11-09（America/New_York）  
目标：本 UI 树（`ui/`）可嵌入、MIT/Apache、少重型框架

## 0. 现有技术栈（已扫）

| 项 | 结论 |
|---|---|
| 框架 | **无 React / Vue / Svelte / jQuery** |
| 形态 | 多页静态 HTML + 自写 CSS + IIFE JS |
| 入口 | `index.html` → `data.js` / `registry.js` / `app.js` |
| Agent | `agent/index.html` + 自研七岗时间轴渲染（CSS track-seg） |
| 状态 | `sessionStorage`；信号三态 critical/low/normal → bad/warn/ok |
| Mention | 已自写 `@harness` 浮层（`#mention-menu`） |
| 构建 | 无 bundler / 无 package.json |
| 体积 | app.js ~944 行；agent/app.js ~576 行；全自包含 |

**兼容原则**：优先 vanilla CDN / UMD、0 框架依赖；引入 React-only 库（如 TanStack Table 主路径）成本过高。

---

## 1) 可编辑表格 / 数据网格

| 名字 | 许可 | 体积 / 依赖 | 与现栈兼容 | 备注 |
|---|---|---|---|---|
| **Tabulator** | MIT | min ~433KB（~103KB gzip）；**0 deps**；core 可 ~120KB + 按需模块 | **最佳**：原生 `new Tabulator(...)`，CDN 即插 | 内置编辑、筛选、排序、校验；暗色主题可 CSS 覆盖 |
| AG Grid Community | MIT | CDN min ~**1.8MB**（含样式）；0 运行时 deps | 可用 vanilla，但相对原型过重 | Community 够用编辑/过滤；Enterprise 商业勿碰 |
| Grid.js | MIT | 号称 ~12KB gz（含 Preact 内嵌）；实测 gzip 约 17KB 级 | vanilla 可用 | 轻量读表好；**单元格编辑弱于 Tabulator** |
| TanStack Table | MIT | headless；需自己写 DOM；官方示例主推 React/Vue/Solid | **不推荐现栈** | 无 UI，要自建编辑层，等于重写 |
| Handsontable | 商业 / 非纯 MIT 路径复杂 | — | 跳过 | 不符合「MIT/Apache 优先」 |

**推荐：Tabulator**（要 Excel 感可再评估 AG Grid Community，但体积差一个数量级）。

---

## 2) 看板 / 画廊

| 名字 | 许可 | 体积 / 依赖 | 与现栈兼容 | 备注 |
|---|---|---|---|---|
| **SortableJS** | MIT | ~46KB / ~18KB gzip；**0 deps** | **极佳**；拖列/拖卡即用 | 看板列 = 多个 Sortable group；类卡片画廊也可用 |
| jKanban | Apache-2.0 | 小；依赖 dragula | vanilla 可用 | 开箱看板，定制自由度低于 Sortable+自写壳 |
| Muuri | MIT | 中等；0 deps（布局引擎） | vanilla | 滤镜+拖拽 masonry 画廊；维护偏静默（0.9.5） |
| 纯 CSS Grid / Flex | — | 0 | 已有 `.entries` 类卡片 | **画廊默认继续自研**，只缺拖拽时加 Sortable |

**推荐：CSS 画廊保留 + SortableJS 补看板拖拽**；要整板开箱再用 jKanban。

---

## 3) 时间轴（Agent 七岗）

| 名字 | 许可 | 体积 / 依赖 | 与现栈兼容 | 备注 |
|---|---|---|---|---|
| **现有自研 track-seg** | 自有 | ~0 增量 | 已贴合七岗日视图 / lamp / KR | **优先保留** |
| vis-timeline | Apache-2.0 **OR** MIT | standalone min ~250KB + CSS | vanilla UMD 可用 | 需缩放/跨日/拖改区间时再上 |
| Frappe Gantt | MIT | 轻量 | vanilla | 偏项目甘特，不是「当日七岗泳道」 |

**推荐：继续自研七岗轴**；只有要「通用时间轴编辑器」才引 vis-timeline。

---

## 4) 信号三态（critical / low / normal）

原型已有：`signalStates` + `.dot.bad|warn|ok` + 筛选下拉。

| 方案 | 许可 | 体积 | 兼容 | 结论 |
|---|---|---|---|---|
| **保持自写 CSS + 小状态机** | 自有 | ~0 | 完美 | **推荐**；三态不值得引组件库 |
| 若要「开关式」三态控件 | — | — | — | 用原生 `<select>` / segmented control CSS 即可 |
| 大 UI kit（Bootstrap/Fluent） | 各异 | 重 | 会污染暗色原型 | 不推荐 |

轻量实现要点（已基本具备）：
1. 状态表：`{ key, label, kind: bad|warn|ok, mode, text }`
2. 渲染：色点 + 文案；切换写 `sessionStorage`
3. 列表按 severity 排序（现有 `bySeverity`）

---

## 5) @harness 一句话输入（mention）

| 名字 | 许可 | 体积 / 依赖 | 与现栈兼容 | 备注 |
|---|---|---|---|---|
| **现有自写 mention** | 自有 | 已在 app.js | 完美 | 键盘上下/回车/定位浮层已有 |
| **Tribute.js** | MIT | ~30KB / ~8.5KB gzip；**0 deps** | input/textarea/contenteditable 均支持 | 要多集合触发（`@` harness、`#` 类）时值得换 |
| At.js | MIT | 需 jQuery | **不兼容原则** | 淘汰 |

**推荐：短期保留自写；** 若要多 trigger / contenteditable 富文本再换 Tribute.js。

---

## 推荐组合（贴合现栈）

### A. 最小增量（首选）

1. **表格**：Tabulator（Artifact / 信号 / 实例表）  
2. **看板拖拽**：SortableJS（任务列；类卡片可选）  
3. **画廊**：继续现有 CSS `.entries`  
4. **七岗时间轴**：继续自研  
5. **信号三态**：继续自研 CSS 状态机  
6. **@harness**：继续自研；或按需 Tribute.js  

预计新增：Tabulator ~100KB gz + Sortable ~18KB gz；**仍无 React**。

### B. 要更强表格虚拟滚动时

把 Tabulator 换成 **AG Grid Community**（MIT），其余同 A。代价：体积升到 MB 级。

### C. 明确不要的

- TanStack Table（缺框架适配层）  
- Handsontable 商业线  
- 整站上 Bubble/Retool 等平台（本次范围是组件，不是平台）  
- jQuery 系 mention（At.js）

---

## 落地顺序建议

1. 信号表 / Artifact 表 → Tabulator（先只读+排序筛选，再开编辑）  
2. Agent 任务列或状态列 → SortableJS  
3. Mention / 三态 / 时间轴 → 不动，直到产品要「多 trigger」或「可拖区间」  


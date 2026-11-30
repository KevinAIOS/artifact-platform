---
name: artifact-platform
description: Platform adapter for Artifacts — sync Name+Reference objects and open ontology (class/signal) to the control panel via platform MCP/API. Use when the user creates or updates Artifacts in chat and they should appear on the panel, or when wiring KevinAIOS/artifact concepts to the product UI. On first use, if task declaration is not yet in standing agent.md, ask once whether to hook it.
---

# Artifact 平台适配

薄适配层：开源底座 [KevinAIOS/artifact](https://github.com/KevinAIOS/artifact) 的概念不变；本 skill 教模型**把同一份对象写进平台 store**，控制面板（原型／台账）读同源 API。

依赖工具：**平台 MCP**（`artifact-platform`）或 HTTP `http://127.0.0.1:8770`。不要绕开平台 store 只写本地 `~/.artifact`。

## Install

用户让你安装本仓库时，在仓库根目录运行 `bash scripts/install.sh`（可重复运行）。它会：

- 建 `~/.artifact-platform/store.json`（已有就不动）
- 起 API `127.0.0.1:8770` 和 UI `127.0.0.1:8766`
- 安装本 skill 和 `artifact-platform` MCP（Claude Code／Codex）
- 本机已有 Grok Bot 时装状态上报，没有就跳过；不安装也不启动 Grok Bot，绝不运行 `grokbot launch`

用 `curl -s http://127.0.0.1:8770/health` 验证，然后打开 http://127.0.0.1:8766 。端口被占、权限不足等失败处理，以及 `--prefix`／`--api-port`／`--ui-port`／`--uninstall` 的用法，见 `harness/INSTALL.md`。

## Agent 自判：事先建 vs 事后找（不要让用户选模式）

**判断写在本 skill，不写进 MCP 工具 schema。** UI 不再提供「直接建｜去会话里找」开关。

模型根据用户话术自行决定：

1. **事先能确定对象**（名称清楚、要挂的类／信号也清楚，或用户明确「建成／新建」）  
   → 立刻 `upsert_artifact` + 需要时 `attach_ontology`。Reference 空着就让服务端生成 `art://…`。
2. **事后／不确定**（「去找」「扫会话」「之前聊过的那个」「从 harness 里捞」）  
   → 仍可先 `upsert` 虚占位（kind=virtual），再扫已发现的本地 harness 会话（Claude／Codex…）补 Reference／类；会话全文扫描未实装时先占位并说明。
3. **一句里名+类齐且解析稳** → 可用 `create_from_utterance`；不稳就退回两步。

原则：**优先 upsert+attach；不确定再扫 harness。禁止逼用户选模式或先填面板表单。**

## 自然语言 → 工具（不要先逼用户填表）

| 用户说法（例） | 工具调用 |
| --- | --- |
| 「把这篇《春天穿搭》建成 Artifact，挂上小红书帖子类」 | 1) `upsert_artifact({name: "春天穿搭", reference?})` 2) `attach_ontology({reference\|name, key:"class", value:"小红书帖子"})` |
| 「某某账号是个虚 Artifact，类=增长账号」 | `upsert_artifact({name:"某某账号", kind:"virtual"})` → `attach_ontology(key:"class", value:"增长账号")` |
| 「给 示例帖子 挂信号 浏览量」 | `attach_ontology({name:"示例帖子", key:"signal", value:"浏览量"})` |
| 「去会话里找增长号A」 | 自判为事后：可先虚占位 upsert，再扫 harness；未实装扫描时说明占位 |
| 一句里名+类都齐且解析稳 | 可用 `create_from_utterance({utterance:"…"})`；解析不准就退回两步调用 |

可选 Reference：用户给了 URL／路径／id 就传入；否则省略，服务端生成 `art://…`（虚占位）。

## 工具（平台 MCP）

1. `upsert_artifact` — 建／改 Name+Reference（面板列表会立刻可见）
2. `resolve_artifact` — 按引用／名／id 找回
3. `attach_ontology` — 挂 class／signal／其它开放性质
4. `query_artifacts` — 按类／名／引用查
5. `list_classes` — 类名短清单（harness 注入用）
6. `create_from_utterance` — 可选 NL 助手
7. `upsert_view` — 建／改 View 定义（积木＋绑定＋布局＋零件／主题／交互／状态）
8. `query_views` — 按名／积木／区域查 View
9. `resolve_view` — 按引用／名／id 找回 View
10. `delete_view` — 按引用／名／id 删掉一张 View，不删 Artifact 和其它 View
11. `update_view_state` — 只写回该 View 的运行时态（`state.selection`／`expanded`／`hiddenSeries`），不改零件树
12. `upsert_series` — 建／改可复用序列（名称、颜色、单位、绑定、固定 `points`）
13. `query_series` — 按名／引用查序列
14. `create_view_from_utterance` — 旧客户端用的一句话建／改 View（模式匹配，不是 LLM）。面板顶部输入框已改为派发本机 harness，模型应优先 `upsert_view` 等结构化工具，不要依赖本接口。说明页、目录树、类卡、序列表可以不带类名。句子明显是在建 Artifact 时返回 `matched: false`，不要抢 `create_from_utterance`
15. `get_theme` — 读整页主题（`store.theme`，含 `surface`）
16. `upsert_theme` — 改整页底色（`store.theme.surface`：`dark`／`light`／`ivory`），合并已有 theme 键，不改 View 或 Artifact。`dark` 或空值恢复默认黑底
17. `upsert_page` — 建／改业务页（店根 `pages[]`，顶栏动态列出，不限数量）。`brick` 为 `canvas`（默认）或 `agent-board`（七岗看板）。省略的字段保持原值；`layout`／`state` 按键合并，传入的 `parts`／`bind`／`theme`／`filters` 整份替换。不写自由 x／y
18. `query_pages` — 按名／引用／积木查业务页，按 `layout.order` 排（即顶栏顺序）
19. `resolve_page` — 按引用（`page://…` 或裸 slug）／名／id 找回一页
20. `update_page_state` — 只合并该页 `state`（看板的「现在」／日期说明／时间轴等），不改零件树
21. `delete_page` — 删掉一页（顶栏随之消失），不删它绑定的 Artifact 或 View
22. `delete_artifact` — 按引用／名／id 删掉恰好一条 Artifact，不批量

HTTP 对等：`POST /artifacts/upsert`、`POST /artifacts/attach`、`POST /artifacts/delete`、`GET /artifacts`、`GET /classes`、`POST /artifacts/from-utterance`；View：`GET /views`、`POST /views/upsert`、`GET /views/<ref>`、`POST /views/state`、`POST /views/delete`、`POST /views/from-utterance`；序列：`GET /series`、`POST /series` 或 `/series/upsert`；整页主题：`GET /theme`、`POST /theme`；业务页：`GET /pages`、`GET /pages/<ref>`、`POST /pages` 或 `/pages/upsert`、`POST /pages/state`、`POST /pages/delete`。

Store 默认：`~/.artifact-platform/store.json`（`ARTIFACT_STORE` 可覆盖）。

## 何时同步上面板

- 用户在聊天里创建／改 Artifact、挂类或信号 → **必须**走平台 MCP／API（本 skill），不要只记在对话里。
- 用户只在开源 CLI／Codex 本地玩、明确说不要进面板 → 可用开源 `artifact` skill；一旦说「同步到面板／台账／控制台」→ 切本 skill。
- 面板顶部一句话交给本机 harness（默认 Claude Code，可 @Codex），由模型调本 skill／MCP 写回同一份店；聊天里直接调这些工具亦可。面板不负责让用户选「建／找」。

## 第一次：任务申报常驻约定

判断写在本 skill，不写进 MCP 工具 schema，也不要每次调用工具都问。

本会话第一次使用平台 MCP／本 skill，且常驻 brief 里还没有 `# BEGIN ARTIFACT TASK DECLARATION` 时：先问用户要不要把任务申报约定写进这些岗位的 `agent.md`（以及已有的 `AGENTS.md`／`CLAUDE.md`）。用户同意后再运行 `artifact hook-standing`，不要擅自写。已经挂过，或用户说过先不要，本会话不再问。

这是一次性询问，不是每轮注入类名清单。



## 自然语言 → View（积木）

用户要「加一张图／看板／时间轴」时，**不要让用户在网站写代码**；拼 View 定义写回店，网页按 `brick` 渲染。

| 用户说法（例） | 工具调用 |
| --- | --- |
| 「把整个背景换成米白／把整页改成白色／把整页改回黑底」 | `upsert_theme({surface:"ivory"|"light"|"dark"})`，不要写成某张 View 的 `theme.surface` |
| 「加一个业务页叫…／再开一页…」 | `upsert_page({name, brick:"canvas"})`，顶栏会出现这一页，不限数量 |
| 「做一页七岗目标活动看板／从空白复刻七岗看板」 | `upsert_page({name:"七岗目标活动看板", reference:"page://agent", brick:"agent-board", parts, state})`，再用 `upsert_artifact` 建岗位／目标／KR／工作项／审查记录，`ontology.board` 必须等于该页 `reference`（默认 `page://agent`） |
| 「在七岗看板上加一个岗位／改目标名字／删一条工作项」 | 改字走 `attach_ontology` 或 `upsert_artifact`；增删卡片走 `upsert_artifact`／`delete_artifact`；版块顺序走 `upsert_page` 的 `parts`。不要改 `agent/data.js` |
| 「给小红书账号类加一个 7 日曝光趋势图，绑信号 exposure_7d」 | 优先手写 `upsert_view({name:"小红书曝光趋势", reference:"view://xhs-exposure-7d", brick:"trend", bind:{class:"小红书账号", signal:"exposure_7d", windowDays:7}, layout:{region:"main", order:2}})`；不要依赖正则 `create_view_from_utterance` |
| 「给增长账号加一个任务看板」／「给增长账号做个任务看板」 | `upsert_view({name:"增长账号看板", brick:"board", bind:{class:"增长账号"}})`（已有同类看板则更新，不另开一张） |
| 「删掉增长任务看板」／「帮我删掉界面上的增长任务看板」 | 先 `query_views` 或 `resolve_view` 确认后，再 `delete_view({name:"增长任务看板"})` 或带 `reference`；只删这一张 View，不动 Artifact |
| 「只要小红书帖子的表」／「Artifact 表只显示小红书帖子」 | `upsert_view({name:"小红书帖子表", brick:"table", bind:{class:"小红书帖子"}})` |
| 「给增长账号做一条时间轴」／「甘特图」／「进度条时间线」／「给小红书帖子做一张并行图」／「泳道图」 | `upsert_view` → `brick=timeline` 或 `parallel`，绑该类 |
| 「加一页说明」／「加一个说明页」／「说明文档」／「加一段说明页」 | `upsert_view` 更新或创建 `view://workspace-doc`（`brick=doc`），不要求类名，已有内容不抹掉 |
| 「工作台目录」／「加一个目录树」 | `upsert_view` 更新或创建 `view://workspace-tree`（`brick=tree`） |
| 「把类卡改成每行5张」／「改成每行四张」／「每行4个」／「卡片墙」／「类业务卡」 | `upsert_view` 更新 `view://class-cards` 的 `layout.columns`，保留已有 `parts` |
| 「紧凑卡片」／「类卡改成紧凑」 | `upsert_view` 更新或创建 `view://class-cards-compact` |
| 「序列表」／「把这些序列做成表」 | `upsert_view` 更新 `view://signal-series-table`，绑店里已有 `seriesRefs`（提到类或信号则筛选） |
| 「七岗时间轴」（没有类、只是名字） | 口头不稳时退回 `upsert_view({name:"七岗时间轴", brick:"timeline", bind:{}, layout:{region:"main", order:3}})` |
| 「加一张趋势图，绑已有那 8 条序列」 | 先 `query_series()` 取 `reference`，再 `upsert_view({name:"信号趋势", reference:"view://signal-trends", brick:"trend", bind:{seriesRefs:["series://growth-a-exposure", "…"]}, layout:{region:"main", order:7}})`。同一组 refs 也可再 `upsert_view` 一张 `brick:"table"` 的序列表 |
| 「给增长号A加一条曝光序列」 | `upsert_series({name:"增长号A 曝光", reference:"series://growth-a-exposure", color:"#0a84ff", unit:"次", bind:{artifact:"art://…", signal:"exposure_7d"}, points:[{t:"2026-11-04", v:120}, …]})`。点必须写进店，不要让前端随机生成 |

从面板顶部来的任务同样走这些工具（默认 Claude Code）。`brick` ∈ `{canvas, table, board, gallery, timeline, parallel, trend, signal-state, harness, tree, doc}`。有 `parts` 时以零件树为准，`brick` 只作分类标签；无 `parts` 时按 `brick` 默认树渲染。未知积木且无零件时网页显示「未支持积木」占位。

`layout`：`{region, order, columns, gap}`，禁止自由 `x`／`y`。更新时未传入的 `parts`／`theme`／`interaction`／`state` 等字段不得抹掉。

| 用户说法（例） | 工具调用 |
| --- | --- |
| 「把这几张类卡改成每行 5 张，点开进台账」 | `upsert_view({name:"类业务卡", reference:"view://class-cards", brick:"canvas", bind:{source:"classes"}, layout:{region:"main", columns:5, gap:16}, parts:[{type:"card-slot", slots:{kicker:"summary", title:"name", body:"desc", status:"tasks", action:{kind:"open", href:"overview-ledger.html?id={id}"}}}], interaction:{click:"open", select:"multi"}})` |
| 「选中这三张类卡」 | `update_view_state({reference:"view://class-cards", selection:["xhs-growth","douyin-growth","store-ops"]})` |
| 「把增长号A拖到完成列」 | `attach_ontology({name:"增长号A", key:"status", value:"done"})`（看板读 `ontology.status`，缺省 `todo`） |

工具：`upsert_view`／`query_views`／`resolve_view`／`update_view_state`／`upsert_series`／`query_series`／`create_view_from_utterance`；业务页用 `upsert_page`／`query_pages`／`resolve_page`／`update_page_state`／`delete_page`。HTTP：`GET /views`、`GET /views/query`、`GET /views/<ref|id|name>`、`POST /views` 或 `/views/upsert`、`POST /views/state`、`POST /views/from-utterance`、`GET /series`、`POST /series` 或 `/series/upsert`。写回选择／树展开／趋势图序列显隐用 `POST /views/state`（`state.selection`／`expanded`／`hiddenSeries`，只合并传入的键）；同一组 `seriesRefs` 的序列表会跟着隐藏对应行（去掉，不是变淡），图例切换也会写到兄弟 View。看板换列用 `POST /artifacts/attach`（`key=status`, `value=todo|doing|done`）。说明页可改已有块的文字，也可增删段落／标题／列表，并可拖拽重排块，经 `POST /views/upsert` 写回完整 `parts`（未传的 theme／interaction／state／layout 保持原值）。时间轴／并行图绑真实对象，没有对象时显示「暂无对象」，不用假阶段名。有日期的画在日期轴上；未标日期的另列一行，不按店内顺序冒充档期。全无日期时仍按店内顺序排，不画日期轴。趋势图按单位分面板，同一单位量级差约 5 倍及以上再拆轴；和序列表通过 `bind.seriesRefs`（或 `bind.series`）引用同一组店内序列。怎么用自然语言要一张图，见 `NL_VIEWS.md`。第一期不做公式引擎。

## 怎么用自然语言要一张图

用户说「给某某类加一个看板／趋势图／表／时间轴／甘特图／并行图／泳道图」，或「加一页说明」「说明文档」「工作台目录」「把类卡改成每行5张」「改成每行四张」「卡片墙」「把这些序列做成表」时，**优先 `upsert_view`**（已有同类 View 则更新，不要另开一张），不要让用户在网站写代码。不要依赖正则 `create_view_from_utterance`（旧客户端入口，面板已不再调用）。成功后写进同一份店，面板刷新（顶部输入框在 harness 结束后会重挂 `#views-root`）就能看见。句子是「把《春天穿搭》建成 Artifact，挂上小红书帖子类」这种时，走 `upsert_artifact`／`attach_ontology`（或稳妥时的 `create_from_utterance`），不要当成图。更短的对照表见 `NL_VIEWS.md`。面板顶部默认把这句话交给本机 Claude Code；用户写了 `@Codex` 才改走 Codex。

## 不做

- 不替代开源底座定义；类仍不是本体。
- 不要求先登记才能干活。
- 不每轮全量塞 Artifact 列表；类名清单由 harness／`list_classes` 注入。
- 不把「建 vs 找」做成 MCP 参数或 UI 模式开关。
- 不把第一次任务申报询问做成 MCP 工具参数；已挂过或用户拒绝后，本会话不再问。

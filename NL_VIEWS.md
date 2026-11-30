# 怎么用自然语言要一张图

面板顶部输入框把这句话交给**本机 harness**（默认 Claude Code；可 `@Codex` 指定 Codex）。Harness 会读平台目录里的 `SKILL.md`，调用 artifact-platform MCP（优先 `upsert_view`、`upsert_page`、`upsert_artifact`、`attach_ontology`、`query_*`、`upsert_series` 等）写回**同一份店**，刷新控制面板就能看见。

- HTTP：`POST /harnesses/dispatch`，body `{ "utterance": "…", "harnessId"?: "claude"|"codex" }`，立刻返回 `{ jobId, harness, status:"running" }`
- 轮询：`GET /harnesses/jobs/<jobId>`，直到 `done` / `error`
- 不要在这句话里写代码或 JSON。定义已经清楚时，仍可直接 `upsert_view`。

**顶部输入框不再走模式匹配。** 服务端的 `POST /views/from-utterance`／MCP `create_view_from_utterance` 仍留给旧客户端，店内仍是正则匹配，但面板不会调用它；模型也不应依赖它，应直接调结构化 `upsert_*` 工具。

| 你可以说 | 期望得到 |
| --- | --- |
| 给增长账号加一个任务看板 | 一张绑「增长账号」的看板（已有则更新） |
| 给小红书帖子加一个 7 日浏览量趋势图 | 一张趋势图，`windowDays=7`，能配上的 `seriesRefs` 会一并带上 |
| 只要小红书帖子的表 | 一张只显示该类对象的表 |
| 给增长账号做一条时间轴／甘特图／进度条时间线 | 一条绑该类对象的时间轴 |
| 给小红书帖子做一张并行图／泳道图 | 一张绑该类对象的并行图 |
| 加一页说明／加一个说明页／说明文档／加一段说明页 | 更新或创建说明页（`view://workspace-doc`），不要求类名；已有段落不会被抹掉 |
| 工作台目录／加一个目录树 | 更新或创建目录树（`view://workspace-tree`） |
| 把类卡改成每行5张／改成每行四张／每行4个／卡片墙／类业务卡 | 更新 `view://class-cards` 的 `layout.columns`，保留已有零件 |
| 紧凑卡片／类卡改成紧凑 | 更新或创建 `view://class-cards-compact` |
| 序列表／把这些序列做成表 | 一张绑已有序列的表（提到类或信号则筛选） |
| 序列卡／把这些序列做成小卡片 | 一张 `brick=canvas` 的序列卡墙：`parts` 含 `series-card`，`bind.seriesRefs` 绑已有序列，`layout.columns` 常用 5 |
| 图文卡／每张序列卡旁边配一段文字说明 | `brick=canvas`，`parts` 按格子顺序交替写 `series-card`（带 `seriesRef`）和 `text-card`（`title`／`body` 为字面文字）；混排规则见 `VIEW_PROTOCOL.md` §5「画布混排」 |
| 第一行放类卡，下面放序列卡和文字 | 同一张 canvas：先若干 `card-slot`（`bind.source=classes`，第 N 个零件取第 N 个类），再 `series-card`／`text-card`；不要拆成两张 View，也不会互相丢弃 |
| 把工作台说明换成米白背景 | 更新 `view://workspace-doc` 的 `theme.surface=ivory`（米白），保留已有 `accent`／`parts`／`layout` 等 |
| 把类业务卡背景换成白色 | `view://class-cards` 的 `theme.surface=light`（白） |
| 把这页改回黑底 | 若指某一张 View：该 View 的 `theme.surface=dark`（或去掉该字段）；若指整页：见下行 |
| 把整个背景换成米白／把整页改成白色／把整页底改成米白 | 更新店级 `store.theme.surface`（`ivory` 或 `light`），换整页底色和顶栏，不是某一张 View |
| 把整页改回黑底／整个背景改回黑色 | `upsert_theme({surface:"dark"})`，去掉整页 surface，恢复默认黑底 |
| 加一个业务页叫「本周复盘」／再开一页 | `upsert_page({name:"本周复盘", brick:"canvas"})`，顶栏多一项，点进去是空页；不限数量 |
| 做一页七岗目标活动看板／从空白把七岗看板复刻出来 | 先 `upsert_page`（`reference:"page://agent"`, `brick:"agent-board"`，带 `parts` 和 `state`），再为岗位／目标／KR／工作项／审查记录各 `upsert_artifact`，`ontology.board` 等于该页 reference。详见 `VIEW_PROTOCOL.md`「业务页 Page」和 `scripts/recreate_agent_page.py` |
| 在七岗看板上加一个岗位／把目标改个名字／删掉一条工作项 | 页内可改字、增删卡片，写回同一份店；MCP 等价于 `upsert_artifact`／`attach_ontology`／`delete_artifact`。不要改 `agent/data.js` |

若这句话其实是在建对象（例如「把《春天穿搭》建成 Artifact，挂上小红书帖子类」），同样交给 harness，由它走 `upsert_artifact`／`attach_ontology`（或稳妥时的 `create_from_utterance`）。

第一期不做公式引擎，也不做自由 x／y 画布。

写零件时注意：只写 `card-slot`／`series-card`／`text-card`／`tree`／`doc-block`／`table`／`series` 这些已支持类型；写了别的 `type` 面板会显示一格灰色「未支持零件」占位，不会整页挂掉。`bind.source=classes` 读的是店里的平台类（`GET /classes`）。时间轴不要留空 `bind`，空 bind 显示「暂无对象」。

**换某一张 View 的纸面。** 只有黑（`dark`，默认）、白（`light`）、米白（`ivory`）三套，挂在该 View 的 `theme.surface` 上，不是零件。用户不用说 JSON。Harness 用 `upsert_view` 写 `theme.surface`（英文键）；写入前先读出原 `theme`，合并后再写，未提到的 theme 键（如 `accent`）必须保持原值，`parts`／`layout`／`state` 也不动。

**换整页底色。** 同一套三色，写在店根 `store.theme.surface`。用户说「把整个背景换成米白」「把整页改成白色」「把整页改回黑底」时，走 `upsert_theme`（或 `POST /theme`），不要误写成某张 View。这会换页面底、顶栏和四周的底；各 View 自己的 `theme.surface` 仍可单独设定。没有颜色选择器，说其他颜色时如实回复只支持这三套。详见 `VIEW_PROTOCOL.md`。

# View 协议（第一版）

- **定稿**：2026-11-10（America/New_York，下午补 hiddenSeries 共享、说明页增删、时间轴／并行绑定、自然语言建 View；晚间补 text-card、画布混排、未支持零件占位格、classes 数据源、空 bind、selection 写回格式、店写入加锁）
- **更新**：2026-11-11（America/New_York，补 `theme.surface` 按 View 换纸面、店级 `store.theme.surface` 换整页底色，以及店根 `pages[]` 业务页）
- **依据**：需求页「以对象为中心的工作台」；已确认：写回提前、画布按定义摆零件（不是自由拖位置）
- **相关**：`VIEW_AND_HARNESS_PLAN.md`（主路径仍是自然语言 → harness → MCP → 店 → 面板渲染）

对象层（Name + Reference、类、信号）不变。本协议只补 View：零件怎么拼、怎么排、怎么点选／拖拽，以及如何写回同一份店。

---

## 1. 原则

- **画布是渲染器，不是编辑器。** 位置来自定义里的 `layout.columns`／`order`／`gap`，用户不在网页上拖零件坐标，也不写代码。
- **`brick` 保留为快捷方式。** 没有 `parts` 时，按 `brick` 用内置默认零件树渲染（兼容现有表／看板／趋势／时间轴）。有 `parts` 时以零件树为准，`brick` 只作分类标签。
- **写回与面板同源。** 选择写在该 View 的 `state`；看板换列写在对象性质上。刷新后应还在。
- **先能跑，不扩成大平台。** 第一版不做人机协同编辑、不写自由 x/y、不做公式引擎。

---

## 2. View 对象字段

```json
{
  "id": "uuid",
  "name": "类业务卡",
  "reference": "view://class-cards",
  "brick": "canvas",
  "bind": { "source": "classes" },
  "layout": { "region": "main", "order": 0, "columns": 5, "gap": 16 },
  "parts": [
    {
      "id": "card",
      "type": "card-slot",
      "slots": {
        "kicker": "summary",
        "title": "name",
        "body": "desc",
        "status": "tasks",
        "action": { "kind": "open", "href": "overview-ledger.html?id={id}" }
      }
    }
  ],
  "theme": {},
  "interaction": { "click": "open", "select": "multi", "drag": "none" },
  "state": { "selection": [] },
  "filters": []
}
```

| 字段 | 含义 | 备注 |
|---|---|---|
| `name` / `reference` / `id` | 与 Artifact 相同的指认方式 | `reference` 缺省生成 `view://<uuid>` |
| `brick` | 快捷类型或分类标签 | 白名单见下；有 `parts` 时不单独决定渲染 |
| `bind` | 这组看法绑哪些对象 | 见 §3 |
| `layout` | 怎么排 | 见 §4；**禁止**自由 `x`／`y` |
| `parts` | 零件树 | 可空；空则用 `brick` 默认树 |
| `theme` | 可选主题 | 如说明页 `accent`、纸面 `surface`（见下「纸面 `theme.surface`」）；没有就用面板默认 |
| `interaction` | 能否点、选、拖 | 见 §6 |
| `state` | 运行时态，要落店 | 第一版只要求 `selection` |
| `filters` | 附加筛选 | 保持原字段，第一版可空 |

### 纸面 `theme.surface`

按 **View** 换这一截的纸面（顶栏和其他 View 不一定一起变）。是 `view.theme` 里的一个键，**不是零件**，不要写进 `parts`。整页底色（body／顶栏／页面底）走店级 `store.theme.surface`，见下「整页 `store.theme.surface`」。

| 写入值（英文键） | 中文名 | 外观 | 读取时也接受的别名（大小写不敏感） |
|---|---|---|---|
| `dark` | 黑 | 现在的默认：纯黑纸、浅色字 | `black`、`黑` |
| `light` | 白 | 白纸、深色字 | `white`、`白` |
| `ivory` | 米白 | 暖米白纸、深棕字，与白能分辨 | `cream`、`offwhite`、`off-white`、`米白` |

- 没有 `theme.surface` 或值认不出：保持现在的暗色，不改外观。写回时用英文键。
- 换纸面必须整套换令牌：底色（`--bg`）、卡片色（`--card`／`--raised`）、分隔线（`--line`）、字色（`--ink`／`--ink-2`／`--muted`）与 `color-scheme` 一起换，不能只改背景，否则浅纸配浅字读不清。蓝／绿／橙／红状态色沿用。
- 面板实现：View 根节点挂 `data-surface="light|ivory"`（`dark` 即默认，不挂）；这一截纸用 `--bg` 打底，里面的卡片、看板列、表头仍用 `--card`／`--raised`。浅纸可以坐在黑色首页上；若同时设了整页 `store.theme.surface`，页面底也会换成对应预设。View 自己的 surface 优先作用于这一截纸，可以和整页底不一样。
- 与 `theme.accent`、`part.theme.titleColor` 并存，互不冲掉。更新 surface 时，未传入的其他 theme 键保持原值。

### 整页 `store.theme.surface`

换**整页底色**（`body`、顶栏、页面四周的底，不只是某一张 View 的纸）。同样只有黑／白／米白三套，键和别名与上表相同。存在店根上的 `theme`，**不是** View，也**不是**零件。

- 读写：`GET /theme`、`POST /theme`（或 `/theme/upsert`），MCP `get_theme`／`upsert_theme`。只合并 `store.theme`，不改 Artifact 或 View。
- 没有该字段或值为 `dark`：整页保持现在的纯黑底。写回 `dark` 或空值时去掉该字段。
- 与 `view.theme.surface` 互不影响：整页可以是米白，某一张 View 仍可单独是白或黑。
- 面板实现：`<html data-surface="light|ivory">`，令牌与 View 纸面共用；`dark` 不挂属性。


`brick` 白名单（兼容旧值，并加上画布）：

`canvas` · `table` · `board` · `gallery` · `timeline` · `parallel` · `trend` · `signal-state` · `harness` · `tree` · `doc`

未知 `brick` 且无 `parts` 时，面板显示「未支持积木」，不崩。

---

## 3. 绑定 `bind`

| 键 | 含义 |
|---|---|
| `source` | `artifacts`（默认）或 `classes`（**店里的平台类**，经 `GET /classes` 读取，见下） |
| `class` | 按类名筛 Artifact |
| `signal` | 绑信号名（趋势等） |
| `refs` | 明确对象引用列表 |
| `windowDays` | 趋势窗口，可选 |
| `seriesRefs` 或 `series` | 可复用序列引用列表（`series://…`）。趋势图、序列表、以及 canvas 的 `series-card` 共用同一组 refs |

筛完的对象列表按顺序交给零件渲染。

**`source=classes` 的数据源**：面板从 `GET /classes` 读平台类，不再用面板原型里硬编码的 `DATA.classes`。`GET /classes` 是只读接口，返回：

```json
{ "ok": true,
  "classes": ["增长账号", "小红书帖子"],
  "items": [ { "id": "增长账号", "name": "增长账号", "reference": "class://增长账号",
               "desc": "", "noun": "实例", "count": 1, "status": {"doing": 1},
               "instances": [ {"reference": "art://…", "name": "增长号A", "kind": "virtual"} ] } ] }
```

`items` = 店里显式的 `store.classes` 集合（可选；名字字符串或 `{id,name,desc,summary,tasks,…}` 对象，原样透传）∪ Artifact 上 `ontology.class` 出现过的类名，按此顺序去重。`classes` 仍是类名数组（旧客户端／harness 注入兼容）。接口不写店。card-slot 可读的类字段：`id`、`name`、`desc`、`summary`（缺省「N 个实例」）、`tasks`（缺省「N 个进行中」，按实例 `ontology.status=doing` 计）、`class`、`kind`、`reference`。店里取不到时显示「暂无对象」，不回退原型假数据。`source=classes` 时，选择态用类的 `id`（缺省为类名）写入 `state.selection`。

**空 Artifact 绑定**：`bind={}`，或 `bind.refs=[]` 且没有 `bind.class`，对时间轴（`brick=timeline`）意味着「没有绑定对象」，显示「暂无对象」，**不**回退成全部 Artifact。（`brick=table` 的 `view://all-artifacts-table` 仍以 `bind={}` 表示全部对象，不受影响。）绑了 `seriesRefs` 时，趋势／序列表从店里的 `series` 集合取固定 `points`，不在前端随机生成。canvas 的格子由零件逐个产生（见 §5「画布混排」）：`card-slot` 取 `source=classes`（类）或 `bind.class`／`bind.refs`（Artifact）；`series-card` 取 `part.seriesRef`，或在没有任何零件写 `seriesRef` 时铺开 `bind.seriesRefs`（或 `bind.series`）。两者可以同时出现在一张 canvas 里，互不丢弃。

---

## 4. 布局 `layout`

| 键 | 含义 | 默认 |
|---|---|---|
| `region` | 挂在面板哪一区 | `main` |
| `order` | 区内顺序 | `0` |
| `columns` | 每行几个零件／卡片 | `1`；类业务卡样例为 `5` |
| `gap` | 间距（像素） | 面板默认 |

不写绝对坐标。以后若要「每行不同列数」，另开一块 View 或在 `parts` 里加分组，不在第一版做自由画布。

---

## 5. 零件 `parts[]`

第一批类型：

| `type` | 职责 | 第一期要能 |
|---|---|---|
| `canvas` | 容器，按 `columns` 排子零件 | 可省略，View 根即可当画布 |
| `card-slot` | 可换皮对象框 | 槽位：`kicker`／`title`／`body`／`status`／`action` |
| `tree` | 带图标、可展开的层级节点 | `parts[].nodes`（`id`／`name`／`icon`／`children` 或扁平 `parent`）；缺省则用对象 `ontology.parent`／`ontology.icon` 组树。节点可点跳详情／台账 |
| `table` | 用格子铺开 | 旧 `brick=table` 默认列仍可用；若 `bind.seriesRefs` 则列出同一组序列 |
| `doc-block` | 标题／段落／列表 | `parts[].blocks`：`{type:"heading"|"paragraph"|"list", text?, items?}`。`theme.accent`（`#0a84ff` 或 `violet` 等）给标题和边条上色 |
| `series` | 引用店里的可复用序列 | 序列本体在 `store.series`，不在零件里存点；图／表通过 `bind.seriesRefs` 取同一组。此类型只是引用，本身不渲染小卡 |
| `series-card` | 单条序列的迷你卡（可多选，见 §6） | 标题为序列名；中间用该序列 `points` 画一条 sparkline（用序列 `color`，无图例、无多面板、无 Y 轴刻度）；底部为按 `t` 排序后的最新有效值 + `unit`。若某个 `series-card` 的 `part.theme.titleColor` 有值，只给这一张卡的标题设颜色，不读 `view.theme.titleColor`。零件可带 `seriesRef`；有多张 `series-card` 时按零件逐张渲染，各自取自己的 theme。布局沿用 `view.layout.columns`／`gap`，与 `card-slot` 相同。常见为 5 列多卡。`brick=canvas` 或零件树里出现均可渲染；有 `series-card` 且绑了 `seriesRefs` 时不要回退到 Artifact 列表 |

| `text-card` | 纯文字卡 | 只有**标题（粗体）+ 正文**，无 sparkline、无数值。读 `part.title`／`part.body`；也接受 `part.slots.title`／`part.slots.body`、`part.text.title`／`part.text.body`，或 `part.text` 为字符串时当正文。值是**字面文字**，不是对象字段路径。盒子尺寸与 `series-card` 一致（同 padding、同最小高度，同行等高）；标题单行省略号、正文最多 4 行省略，完整文字在 `title` 提示里，长文本不撑破格子。`interaction.select` 开启且零件有 `id` 时可选中，选中值为零件 `id` |

### 画布混排（canvas 格子）

`brick=canvas`，或 `parts` 里出现 `card-slot`／`series-card`／`text-card` 时，按**零件顺序逐个出格子**，每个零件按自己的 `type` 独立渲染，填进同一张 `layout.columns`／`gap` 网格。外层 `type=canvas` 容器会被展开，子零件按顺序参与。

| 零件 | 出几格 |
|---|---|
| `card-slot`（全 View 只有 **1 个**，且没写对象引用） | 模板：绑定的每个对象一格（类业务卡等旧定义） |
| `card-slot`（**多个**） | 每个零件一格：第 N 个 `card-slot` 取绑定列表里第 N 个对象；对象不够时该格显示「暂无对象」 |
| `card-slot` 带 `ref`／`reference`／`itemRef` | 一格，绑这个对象（按 reference／id／name 匹配） |
| `series-card` 带 `seriesRef` | 一格；店里找不到这条序列时显示「店里没有这条序列」 |
| `series-card` 不带 `seriesRef`（且全 View 没有零件写 `seriesRef`） | 铺开 `bind.seriesRefs`，每条序列一格 |
| `text-card` | 一格 |
| `series` | 只是引用，不出格子 |
| 其它／未知 `type`（含缺 `type`） | **一格灰色占位**，文字「未支持零件」，下面小字写出 `type`；DOM：`.part-placeholder.unknown-part[data-type=<type>]` |

未知零件只影响它自己那一格，同一 View 其它格子照常渲染，不会整页挂掉，也不静默跳过。只含 `tree`／`doc-block`／`table`／`series` 这类整块零件（没有上面三种格子零件）的 View 仍走原来的整块渲染。

店里的可复用序列 `store.series[]`：

```json
{
  "id": "uuid",
  "name": "增长号A 曝光",
  "reference": "series://growth-a-exposure",
  "color": "#0a84ff",
  "unit": "次",
  "bind": { "artifact": "art://…", "signal": "exposure_7d" },
  "points": [ {"t": "2026-11-04", "v": 120}, {"t": "2026-11-05", "v": 132} ]
}
```

点是写进店的固定数字。工具：`upsert_series`／`query_series`；HTTP：`GET /series`、`POST /series` 或 `/series/upsert`。

槽位值是对象字段路径或字面说明：

- 简写：`name`、`reference`、`kind`、`desc`、`class`、`summary`、`tasks`
- `action`：`{ "kind": "open", "href": "overview.html?id={id}" }`，`{id}`／`{reference}` 会被替换
- 同一批对象换皮：另写一个 View，改 `parts[].slots` 和 `layout.columns`，不改对象模型

---

## 6. 交互与写回

`interaction`：

| 键 | 取值 | 写回 |
|---|---|---|
| `click` | `none`／`open` | 不写店；按槽位 `action` 或默认对象页跳转 |
| `select` | `none`／`single`／`multi` | **写回** `state.selection`（引用或 id 数组）。canvas 里 `card-slot`、`series-card`、带 `id` 的 `text-card` 都有复选框和 `data-id`；`series-card` 的选中值是序列 `reference`（如 `series://growth-a-exposure`），card-slot 是对象／类的 `id`。占位格不可选 |
| `drag` | `none`／`board-column` | **写回** 对象性质（默认 `ontology.status`，值为列键：`todo`／`doing`／`done`） |

**点选写回**：勾复选框，或点卡片本身（能跳转的卡——`click=open` 且有 `action` 链接——用 Cmd／Ctrl+点选；不能跳转的卡如 `series-card`／`text-card` 直接点选）。每次变化发：

```http
POST /views/state
{ "reference": "view://…", "state": { "selection": ["series://growth-a-exposure", "series://growth-a-follows"] } }
```

同一张 View 的写回在前端串行：上一个请求未回时只记「待写」，回来后再用**当前最新**选中发一次，避免两次并发 POST 乱序让旧选中覆盖新选中。刷新后按 `state.selection` 恢复勾选。目录树的选中走同一格式。

写回接口（与 `upsert_view` 同源店）：

- `POST /views/state` 或 MCP `update_view_state`：`{ reference, selection }` 和／或 `{ reference, state }`。`state` 可带 `selection`，树积木的 `expanded`（当前展开的文件夹节点 id 数组），以及趋势图的 `hiddenSeries`（被隐藏的序列 reference 数组）。只改该 View 的 `state`，不重写零件树。写回时只合并传入的键，不覆盖未传的 `selection`／`expanded`／`hiddenSeries`。`expanded` 缺省（字段不存在）时目录默认全开；字段存在（包括空数组）则按它渲染。`hiddenSeries` 缺省或为空数组时全部序列可见；图例点击切换显隐。隐藏的序列不画进该趋势的面板（Y 轴按剩余序列重算），图例项仍保留以便再点开。序列表也要读 `hiddenSeries`：**隐藏的序列从行里去掉**（不是变淡），并在表头下注明已按图例隐藏几条。因为趋势图和序列表是两张 View（如 `view://signal-trends` 与 `view://signal-series-table`）但共用同一组 `seriesRefs`，表会合并兄弟 View 的 `hiddenSeries`；图例切换时也会把同一组 `hiddenSeries` 写到这些兄弟 View（仍只合并这一键，不抹掉其它 state）。刷新后图上藏的线，表里对应行也不再出现。
- 看板拖拽：改对象 `ontology.status`（`attach_ontology` 或专用 `POST /artifacts/attach`），再刷新面板应停在新列。

选择与拖拽都不能只停在前端动画。

---

## 7. 兼容现有店

已有的 4 条 View（表／看板／趋势／时间轴）不改也能渲染：`parts` 为空时走原来的 `brick` 默认树。

`public_view` 必须原样带出 `parts`／`theme`／`interaction`／`state`，以及 `layout.columns`、`layout.gap`。不得再只返回 `region` 和 `order`。

`upsert_view` 对未传入的新字段保持原值（更新时不抹掉 `parts`／`state`）。

---

## 8. 本轮要落地的样例（第二期提前写回）

1. **类业务卡** `view://class-cards`：`source=classes`，每行 5 张，槽位对齐现有类卡（顶栏摘要、标题、说明、进行中任务、实例台账动作），`click=open`，`select=multi`，选中写入 `state.selection`。
2. **另一套卡片结构** `view://class-cards-compact`：同一批类，更紧凑槽位（只留标题和摘要），证明换皮不改对象。
3. **增长任务看板**：拖到另一列时，把该 Artifact 的 `ontology.status` 写回店。
4. **工作台目录** `view://workspace-tree`：`brick=tree`，`parts` 里写带图标节点（工作台 → 类 → 小红书帖子／增长账号 → 春天穿搭／增长号A）。节点可点（有对象则跳现有详情／台账）；`interaction.select=multi` 时选中写回 `state.selection`（与类卡同一 `POST /views/state`）。展开／收起写回同一接口的 `state.expanded`，不覆盖 `selection`。
5. **工作台说明** `view://workspace-doc`：`brick=doc`，`theme.accent` 用紫（`violet` 或 `#bf5af2`，可换），`parts[].blocks` 为标题／段落／列表，文案说明「这是用文档块拼的说明页，对象仍在店里」。已有标题／段落／列表项可在页内改字，失焦后经 `POST /views/upsert`（或 MCP `upsert_view`）把完整 `parts` 写回定义；未传的 `theme`／`interaction`／`state`／`layout` 保持原值。页内可加段落／标题／列表，可删已有块，列表里可加一项或删一项。块可拖拽重排，松手后把重排后的完整 `parts` 写回（theme／interaction／state／layout 保持原值）。不支持协同编辑或斜杠菜单。不是完整文档编辑器。
6. **多序列趋势 + 同一组序列表**：店里至少 8 条 `series`（不同颜色，每条不少于 7 个按日点）。`view://signal-trends`（`brick=trend`）和 `view://signal-series-table`（`brick=table`）共用同一组 `bind.seriesRefs`。趋势图先按序列 `unit` 分面板（各自 Y 轴）；同一单位内若序列最大点的最大对数间隔约 ≥ 5 倍，再按量级拆成两张（或确实需要时更多）面板，例如「单位 次·小量级（28–172）」与「单位 次·大量级（860–1512）」。差距不够则仍共用一轴（「人」保持一张）。表仍是一张，列出序列名、单位、各日值和最近读数。图例点击把该序列 reference 写入／移出 `state.hiddenSeries`，不覆盖 `selection`／`expanded`。改店里某条 `point` 后两处一起变。`view://xhs-exposure-7d` 也绑真实 `seriesRefs`（至少 `series://xhs-exposure-total`），走同一套序列趋势渲染，不再画随机样例点。

---

## 9. 时间轴与并行图

`brick=timeline`／`brick=parallel` 按 `bind`（`class`／`refs`）绑真实 Artifact（时间轴：`bind={}` 或 `refs=[]` 且无 `class` 时不绑任何对象，显示「暂无对象」，见 §3；并行图本轮未改，仍为空绑定=全部对象），不再用「规划／执行／复盘」或「账号注册／发帖／审核」这类假数据。筛完没有对象时显示「暂无对象」。

- **时间轴**：用对象上的日期（`ontology` 或字段里的 `created`／`updated`／`due`／`start`／`end` 等，有则按时间排，轴上标出起止日期）。都没有日期时按店内顺序排，并注明「按店内顺序（对象暂无日期）」，不画日期轴。部分有日期、部分没有时，有日期的留在日期轴上；未标日期的另列在「未标日期」一行（按店内顺序，不对齐日期轴），并加一句短说明。不要给缺日期的对象编造档期，也不要把它们按店内顺序百分比画到日期轴上。段较窄时隐藏条内日期字（完整区间仍在 `title`），名称放不下则省略号。空绑定时显示「暂无对象」。段上写对象名和日期，可点回该 Artifact。
- **并行图**：默认一条对象一条泳道；若 `parts` 里声明了 `lanes`，按声明来。有日期的道按日期范围排在日期轴上；未标日期的另列在「未标日期」，不对齐日期轴，避免看起来像从轴起点开始的档期。全部没有日期时，仍用 `ontology.status`（`todo`／`doing`／`done`）估算道长，不画日期轴，不用随机百分比。也可点到对象。

样例：`view://smoke-timeline`（对象时间轴）、`view://object-parallel`（对象并行图），绑定现有的春天穿搭、增长号A。

---

## 10. 自然语言要一张图

面板顶部那句话交给**本机 harness**（默认 Claude Code，可 `@Codex`），由模型读 `SKILL.md`、调平台 MCP（优先 `upsert_view`／`upsert_artifact` 等结构化工具）写回**同一份店**，刷新后出现。HTTP：`POST /harnesses/dispatch`，轮询 `GET /harnesses/jobs/<jobId>`。面板顶部不再走模式匹配。

旧客户端仍可用下面这条正则入口（店内仍是模式匹配，不是语言模型）；面板不会调用它：

- HTTP：`POST /views/from-utterance`，body `{ "utterance": "…" }`
- MCP：`create_view_from_utterance`
- 店函数：`create_view_from_utterance`

至少能听懂：

- 「给{类}加一个任务看板」→ `brick=board`，`bind.class` 为该类
- 「给{类}加一个 7 日{信号}趋势图」→ `brick=trend`，带 `class`／`signal`／`windowDays`，若店里有匹配序列则写入 `seriesRefs`
- 「只要{类}的表」→ `brick=table`，绑该类
- 「给{类}做一条时间轴／甘特图／进度条时间线」→ `brick=timeline`；「并行图／泳道图／泳道」→ `brick=parallel`
- 「加一页说明／加一个说明页／文档页／说明文档／加一段说明页」→ `brick=doc`（类可选；已有则更新 `view://workspace-doc`，不抹掉已有 `parts`）
- 「目录树／工作台目录」→ `brick=tree`（类可选；已有则更新 `view://workspace-tree`）
- 「类业务卡／卡片墙／把类卡改成每行 N 张／改成每行四张／每行4个」→ 更新或创建 `view://class-cards`（`bind.source=classes`，`layout.columns=N`，更新时保留已有 `parts`）
- 「紧凑卡片／类卡改成紧凑」→ 更新或创建 `view://class-cards-compact`
- 「序列表／把这些序列做成表」→ `brick=table`，绑店里已有 `seriesRefs`（提到类或信号则筛选）

若同一类、同一积木（趋势还要比信号和窗口）已有 View，则更新那一条，不另开重复定义。说明页、目录树、类卡、序列表按固定 reference 复用已有样例。句子明显是在建 Artifact（名+类，例如「把《春天穿搭》建成 Artifact」）时，本接口返回 `matched: false`，不要抢 `create_from_utterance`。用法另见 `NL_VIEWS.md`。

第一期仍然**不做完整公式引擎**，格子表也不做公式；不写自由 x／y 画布。

---

## 11. 店写入安全（并发）

所有写店的函数（`upsert_artifact`／`attach_ontology`／`delete_artifact`／`upsert_view`／`update_view_state`／`delete_view`／`upsert_series`／`create_view_from_utterance`／`upsert_page`／`update_page_state`／`delete_page`）在**整段 读→改→写** 外持有店的独占锁（`fcntl.flock` 锁 `<store>.lock`，跨进程、跨线程；同线程可重入），所以两个并发请求不会互相覆盖更新。`save_store` 自身也取同一把锁，每次写用**独立的临时文件**（`tempfile.mkstemp`，同目录，`<store>.XXXX.tmp`），`fsync` 后 `os.replace` 原子替换，不再共用 `store.json.tmp`。读店不加锁（原子替换保证读到的是完整旧版或完整新版）。HTTP 服务 listen 队列调到 128，突发并发写不会被内核拒连。

验收：并发 `POST /views/state`（`view://signal-trends` 与 `view://signal-series-table` 交替）和 `POST /views/upsert` 全部 `ok`，店仍是合法 JSON，每个写入的键都在，未传的 `hiddenSeries` 等不被抹掉。


---

## 12. 业务页 Page

业务页是店根上的 `pages[]`，和 View 平级，不是某种 View。顶栏从 `GET /pages` 动态列出，不限数量，顺序为 `layout.order`（新建默认追加）。入口是 `page.html?ref=page://…`。旧地址 `agent/index.html` 只跳到 `page.html?ref=page://agent`。

字段与 View 同类：`name`、`reference`（省略则 `page://<uuid>`，裸 slug 会补成 `page://…`）、`brick`、`bind`、`layout`、`parts`、`theme`、`state`、`filters`。`brick` 目前两个：

- `canvas`（默认，顶栏「＋」走这条）：`parts` 里可以是 `{type:"view", ref:"view://…"}` 或 `{type:"text-card", title, body}`。空 `parts` 显示「这页还是空的」。
- `agent-board`（七岗目标活动看板）：结构在 `page.parts`，时钟／日期在 `page.state`（`now`、`dateLabel`、`axis:{start,end}`、`manager`）。对象全部是 Artifact，用 `ontology.board` 等于该页 `reference`（`bind.board` 可改绑定）来圈定；类名默认 岗位／目标／KR／工作项／审查记录（`bind.classes` 可改）。页内改字失焦写回，增删卡片走 Artifact，版块显隐和顺序走 `upsert_page` 的 `parts`。不读 `agent/data.js`，也不做自由拖坐标。

默认 `parts`（七岗）：

```
[
  { "id": "overview", "type": "agent-overview", "title": "总览" },
  { "id": "roles", "type": "agent-roles", "title": "岗位页",
    "parts": [{ "type": "okr-tree" }, { "type": "gantt" }, { "type": "items" }] },
  { "id": "review", "type": "agent-review", "title": "审查台" }
]
```

对象关系（都挂 `ontology.board`）：

- 岗位：`class=岗位`，可选 `title`、`order`、`idleFrom`
- 目标：`class=目标`，`role`＝岗位 reference，可选 `code`、`short`、`order`
- KR：`class=KR`，`parent`＝目标 reference，`role`＝岗位 reference
- 工作项：`class=工作项`，`role`、可选 `kr`，`status`＝`done|doing|blocked`，`start`／`end` 为 `HH:MM`，可选 `summary`、`result`、`blocker:{who,condition}`
- 审查记录：`class=审查记录`，`role`，`at`、`from`／`to`（灯：green／yellow／red／none），`basis`、`reviewer`

写回：

- `POST /pages` 或 `/pages/upsert`（MCP `upsert_page`）：省略字段保持原值；`layout`、`state` 按键合并；传入的 `parts`／`bind`／`theme`／`filters` 整份替换
- `POST /pages/state`（`update_page_state`）：只合并 `state`
- `POST /pages/delete`（`delete_page`）：只删页，不删绑定对象
- 看板对象：`POST /artifacts/upsert`、`/artifacts/attach`、`/artifacts/delete`

从完全空白的店复刻一页七岗看板：先建 Page，再按上面的关系建 Artifact。可跑 `python3 scripts/recreate_agent_page.py`（务必给一个临时 `ARTIFACT_STORE`，不要覆盖正在用的店）。面板顶部也可以直接说「做一页七岗目标活动看板」。

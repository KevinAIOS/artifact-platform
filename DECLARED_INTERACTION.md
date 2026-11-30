# 可声明交互（Declared Interaction）需求

- **状态**：草稿，待审
- **相关**：`VIEW_PROTOCOL.md`（§2 View 字段、§5 零件、§6 交互与写回、§8 样例、§12 业务页）、`NL_VIEWS.md`、`VIEW_AND_HARNESS_PLAN.md`、`SKILL.md`
- **主路径不变**：自然语言 → harness → 平台 MCP → 店 → 面板按声明渲染

对象层（Name + Reference、类、信号）不变。本稿只讨论：面板上「哪块能直接改字、哪块挂哪些快捷动作」怎么由 harness 声明进店，面板怎么照着渲染和写回。

本稿只提需求和选项，不改协议正文，不含实现。标「待定」的地方都还没定。

---

## 1. 名称与一句话定义

**可声明交互**：View（及其零件）上的改字和快捷动作，跟 `parts`／`layout`／`theme` 一样，是**写在店里的声明**。面板只渲染声明了的交互，写回走已有的店接口；没有声明的地方，面板保持只读。

---

## 2. 要解决的问题

现状：

| 能做 | 不能做 |
|---|---|
| harness 经 MCP 改内容：`upsert_view` 改零件文字、`upsert_artifact`／`attach_ontology` 改对象、`delete_*` 删东西 | harness 没法声明「这段文字可以在面板上直接点着改」 |
| 面板按声明渲染 `click`／`select`／`drag`，选中、看板换列能写回 | harness 没法声明「这块上挂一个『删除』／『加一项』按钮」 |
| 面板默认只读（编辑铬已去掉） | 用户想要的轻编辑只剩一条路：每次都回 harness 说一句话 |

遗留：

- `VIEW_PROTOCOL.md` §8 第 5 条写着「工作台说明」可在页内改字、加删块、拖拽重排。这是当时写死在说明页渲染器里的行为，不是声明出来的，现已从面板去掉。
- 如果只把这些按钮写回 doc 渲染器，问题会回来：只有说明页能用，按钮固定，用户没法自定义，别的零件也用不上。

要的是一套**通用**机制：哪个零件、哪个字段、哪个按钮，都由声明决定。

---

## 3. 目标与非目标

### 目标

- harness 能用自然语言 + MCP 给 View／零件声明：
  - 哪些字段可内联改字；
  - 挂哪些快捷动作（标识、标签、作用对象、执行后写回什么）。
- 面板只按声明出现改字入口和按钮；交互结果写回同一份店，刷新后还在。
- 机制与零件类型解耦：第一期只接 `text-card`／`doc-block`，以后别的零件按同一字段接入，不另造一套。
- 现有 `click`／`select`／`drag` 和已有店数据不改也能照常工作。

### 非目标

- **不是再造一个编辑器产品。** 不做低代码搭建器，不做飞书／Notion 式文档产品。
- **不是前端写死的编辑铬。** 不恢复顶栏加号、注册类／信号、说明页固定的「删除／加一项／加段落／加标题／加列表」、整页 contenteditable。
- 不做自定义组件市场、任意 HTML／JS 零件、任意脚本动作。
- 不做公式引擎、自由 x／y 画布、斜杠菜单、富文本工具栏、协同编辑。
- 不在面板里新建 View、Page 或类；这些仍走 harness。
- 第一期不碰业务页 Page（含七岗看板）。

---

## 4. 原则

1. **默认无铬、只读。** 没有声明就没有改字入口、没有按钮，跟现在一样。
2. **声明在店里，与 View 协议同源。** 跟 `parts`／`interaction`／`state` 存在同一个 View 对象里，经 `public_view` 原样带出，不另开配置文件或前端常量。
3. **面板只按声明渲染。** 面板不自己判断「这块看起来能编辑」，也不按零件类型偷偷加按钮。声明认不出时不渲染这项交互，零件照常只读显示。
4. **写回走已有的 MCP／HTTP。** 改零件文字写 View；改对象写 Artifact；改运行时态写 `state`。如需新接口，也只是现有店函数的窄版本（见 §5.4），不另起一套写入路径。
5. **声明由 harness 写入。** 用户对 harness 说一句话，harness 用 `upsert_view` 写声明；面板不提供「开启编辑」「加按钮」的界面。
6. **封闭、可校验。** 能改的字段、能用的动作都在白名单里，店和面板都能校验，不执行声明里带的代码。
7. **写回只改该改的。** 改一个字段不抹掉其它零件、`theme`、`layout`、`state`；跟 §6「只合并传入的键」同一个口径。

---

## 5. 放在协议的哪里

### 5.1 现状回顾

- View 级 `interaction`：`click`（`none`／`open`）、`select`（`none`／`single`／`multi`）、`drag`（`none`／`board-column`）。
- 零件级：只有槽位（`slots`）、字面文字（`title`／`body`）、`blocks`、`theme`，没有交互字段。
- `state`：`selection`／`expanded`／`hiddenSeries`，按键合并。
- 店的现有行为：`upsert_view` 传了 `parts` 或 `interaction` 就**整份替换**；`state` 按键合并。

### 5.2 拆法选项（待定）

| 选项 | 声明放哪 | 好处 | 代价 |
|---|---|---|---|
| **A. 全在 View 级** | `view.interaction.edit[]`、`view.interaction.actions[]`，每条用 `part`（零件 id）／`block` 指认目标 | 交互集中在一个地方，跟现有 `interaction` 同表 | 要靠 id 跨层指认，零件改名或删掉后容易留下悬空声明 |
| **B. 全在零件级** | 每个零件自带 `edit`、`actions`；`doc-block` 的块上也能带 | 声明跟着零件走，删零件声明也一起没了；以后接别的零件很自然 | 没有 View 级总开关，想一键关掉要逐个零件改 |
| **C. 零件级声明 + View 级总开关**（起草倾向） | 零件级同 B；View 级加 `interaction.declared`（`off`／`on`），缺省 `off` | 局部清楚，又能一句话整张关掉；老 View 缺省 `off`，不会被误打开 | 多一个键；要定好「总开关关了、零件上有声明」时怎么办（按关处理） |

下文字段草案按 **C** 写；选 A 或 B 时键名不变，只是挪位置。

### 5.3 字段草案

**View 级（扩展现有 `interaction`）**

| 键 | 取值 | 作用 | 备注 |
|---|---|---|---|
| `click` | 同现在 | 同现在 | 不变 |
| `select` | 同现在 | 同现在 | 不变 |
| `drag` | 同现在 | 同现在 | 不变；`board-column` 不受本稿影响 |
| `declared` | `off`（缺省）／`on` | 总开关：`on` 时才读零件上的 `edit`／`actions`／`reorder` | 缺字段 = `off`，现有店全部保持只读 |

**零件级（新增，可选）**

| 键 | 作用域 | 取值 | 作用 |
|---|---|---|---|
| `edit` | 零件；`doc-block` 也可写在单个块上 | `{ fields: [...], commit?: "blur"|"enter", multiline?: bool, maxLength?: n }` | 声明哪些字段可内联改字，见 §6.1 |
| `actions` | 零件；`doc-block` 也可写在单个块上 | `[{ id, label, op, target?, args?, confirm?, show? }]` | 声明快捷动作，见 §6.2 |
| `reorder` | 零件 | `{ scope: "blocks"|"items", via: "drag"|"buttons" }` | 声明可重排，见 §6.3；第一期可不做 |

**`doc-block` 块要有稳定 `id`**

现在 `blocks` 只有 `{type, text?, items?}`。要改字或挂动作的块，必须带 `id`（harness 写入时补上）。没有 `id` 的块只读显示，不渲染入口。列表项可以是字符串，也可以是 `{id, text}`；要逐项删时须为对象形式（待定，见 §10）。

**示意（选项 C）**

```json
{
  "name": "工作台说明",
  "reference": "view://workspace-doc",
  "brick": "doc",
  "theme": { "accent": "violet" },
  "interaction": { "click": "none", "select": "none", "drag": "none", "declared": "on" },
  "parts": [
    {
      "id": "doc",
      "type": "doc-block",
      "blocks": [
        { "id": "h1", "type": "heading", "text": "这是用文档块拼的说明页" },
        { "id": "p1", "type": "paragraph", "text": "对象仍在店里。",
          "edit": { "fields": ["text"], "commit": "blur", "multiline": true } },
        { "id": "l1", "type": "list",
          "items": [ { "id": "i1", "text": "类卡" }, { "id": "i2", "text": "序列卡" } ],
          "edit": { "fields": ["items[].text"] },
          "actions": [
            { "id": "add", "label": "加一项", "op": "append-item", "args": { "text": "新的一项" } }
          ] }
      ]
    }
  ],
  "state": { "selection": [] }
}
```

### 5.4 写回路径（待定）

| 选项 | 怎么写 | 好处 | 代价 |
|---|---|---|---|
| **W1. 整份 `parts`** | 面板按声明改完本地 `parts`，`POST /views/upsert` 写回完整 `parts`（以前说明页就是这么做的） | 不加新接口 | 面板拿旧 `parts` 时会覆盖 harness 刚写的改动；店无法校验「改的是不是声明过的字段」 |
| **W2. 窄接口按零件写** | 新增 `POST /views/parts/patch`／MCP `patch_view_part`：`{reference, part, block?, item?, set?:{字段:值}, op?, args?}`，店内加锁读改写，并按声明校验 | 只改一处，不会互相覆盖；店拒绝未声明的写入，面板偷不了 | 多一个工具；店要懂白名单 op |
| **W3. 整份 `parts` + 店校验** | 同 W1，店比对新旧 `parts`，只接受声明范围内的差异 | 不加新工具 | 比对逻辑比 W2 复杂，冲突仍可能出现 |

不管选哪种：

- 写对象字段（槽位指向 Artifact 字段）走已有 `upsert_artifact`／`attach_ontology`，不走 View。
- 写运行时态走已有 `POST /views/state`／`update_view_state`。
- 同一张 View 的写回在前端串行，沿用 §6「待写」做法。
- 失败时面板回到店里的值并提示，不留只改了前端的假状态。

---

## 6. 第一批要覆盖的能力

### 6.1 内联改字

**哪些零件、哪些字段可以声明**（白名单；不在表里的声明一律忽略）：

| 零件 | 可写进 `edit.fields` | 写回到哪 | 第一期 |
|---|---|---|---|
| `text-card` | `title`、`body` | View：该零件的字面文字 | 是 |
| `doc-block` 块 | heading／paragraph：`text`；list：`items[].text` | View：该块的文字 | 是 |
| `card-slot` | 槽位名，如 `title`、`body`（且该槽位指向对象字段） | Artifact：`name` 走 `upsert_artifact`；`desc` 及其它 ontology 键走 `attach_ontology` | 否（第二期） |
| `tree` 节点 | `name` | 同 card-slot 规则 | 否 |
| `series-card`、`table`、趋势、看板 | 不开放 | — | 否 |

**行为**

- 有声明的字段：悬停出现轻提示（细下划线或光标变化），点击进入改字；不加工具栏。
- `commit`：`blur`（缺省，失焦写回）或 `enter`（回车写回，`multiline` 时 Cmd／Ctrl+Enter）。`Esc` 放弃。
- 内容不变不写。空字符串是否允许待定（见 §10）。
- 纯文本。不做加粗、链接、斜杠菜单。
- 槽位是字面文字还是对象字段路径，按 §5 现有规则判断；面板据此选写回目标，harness 不需要额外写 `target`。

### 6.2 快捷动作

**一条动作的形状**

| 键 | 必填 | 含义 |
|---|---|---|
| `id` | 是 | 在该零件内唯一；写回时用于指认 |
| `label` | 是 | 按钮文字，harness 按用户原话写（「删除」「加一项」「标为完成」…） |
| `op` | 是 | 动作种类，取值见下（取决于封闭／开放的选择） |
| `target` | 否 | 作用对象：`part`（缺省）／`block`／`item`／`object`（零件绑定的 Artifact）／`view-state` |
| `args` | 否 | 该 `op` 需要的参数，如新块模板、要写的键和值 |
| `confirm` | 否 | 二次确认文案；破坏性 `op` 不写也必须弹确认（待定是否强制） |
| `show` | 否 | `hover`（缺省，悬停才出）／`always` |

**关键分叉：封闭动作表 vs 开放动作（待定）**

| 选项 | `op` 能写什么 | 好处 | 风险／代价 |
|---|---|---|---|
| **甲. 封闭动作表** | 只能是平台给的固定动作（见下表） | 可校验、结果确定、同步写回、好测 | 想要表外的动作得等平台加一种 `op` |
| **乙. 封闭表 + 白名单 MCP 调用** | 甲的全部，加 `op: "mcp"`：`args = { tool, input }`，`tool` 限于店的写工具白名单（如 `attach_ontology`、`update_view_state`、`upsert_artifact`），`input` 里可用 `{id}`／`{reference}`／`{value}` 模板 | 不加 `op` 也能组合出很多动作，仍在店的工具边界内 | 模板替换要严格；`delete_*` 是否进白名单要单独定 |
| **丙. 封闭表 + 派发给 harness** | 甲的全部，加 `op: "harness"`：`args = { utterance }`，点按钮等于把这句话（带上下文对象引用）交给 `POST /harnesses/dispatch` | 最开放，跟主路径一致，什么都能做 | 异步、有费用、结果不确定；面板变成触发器，需要显示进行中和结果 |
| ~~丁. 任意脚本／webhook／自定义组件~~ | — | — | **不做**，列出只为说明边界 |

乙、丙可以都不选、只选一个或都选；都建立在甲的基础上。

**甲的封闭动作表草案**

| `op` | 作用对象 | 执行后写回 | 第一期 |
|---|---|---|---|
| `remove-part` | 零件 | View：从 `parts` 去掉该零件 | 是 |
| `remove-block` | `doc-block` 的块 | View：去掉该块 | 是 |
| `append-item` | list 块 | View：`items` 末尾加 `args.text`（缺省空项并进入改字） | 是 |
| `remove-item` | list 项 | View：去掉该项 | 是 |
| `insert-block` | `doc-block` | View：在当前块后插入 `args.block`（`{type, text?, items?}`，店补 `id`） | 待定 |
| `duplicate-part` | 零件 | View：在后面复制一份，店补新 `id` | 否 |
| `move-up`／`move-down` | 零件／块／项 | View：调换顺序 | 待定（见 §6.3） |
| `set-ontology` | 绑定的 Artifact | `attach_ontology({reference, key: args.key, value: args.value})` | 否（第二期） |
| `set-state` | 本 View | `update_view_state`，只合并 `args.state` 的键 | 否 |
| `delete-artifact` | 绑定的 Artifact | `delete_artifact`，必须确认 | 待定是否允许 |
| `open` | — | 不写店，跳 `args.href`（同现有 `action.kind=open`） | 已有能力，可并入 |

认不出的 `op`：不出按钮，零件照常渲染；开发模式下在控制台提示一行。不画「未支持动作」占位，免得面板上多出铬。

### 6.3 重排

以前说明页的拖拽排序也是写死的。改成声明：

| 选项 | 做法 |
|---|---|
| **R1. 声明拖拽** | 零件上写 `reorder: { scope: "blocks", via: "drag" }`；松手后写回新顺序 |
| **R2. 只用动作** | 不做拖拽，用 `move-up`／`move-down` 两个动作 |
| **R3. 第一期不做** | 重排仍请 harness 改（「把第二段挪到最前」） |

只在零件内部重排（块、列表项）。不涉及 View 在页面上的位置，也不会变成自由 x／y。待定；起草倾向第一期 R3。

---

## 7. 谁来声明、怎么声明

```text
用户一句话
  → harness（读 SKILL.md）
  → resolve_view 读出当前 View
  → 在读出的 parts / interaction 上合并声明
  → upsert_view 写回（parts、interaction 都是整份替换，必须先读后改）
  → 店
  → 面板刷新，按声明出现改字入口／按钮
  → 用户在面板上改字／点按钮 → 按 §5.4 写回店
```

- 声明用现有 `upsert_view` 就够，不强制加新工具。
- 若 §5.4 选 W2，新增的 `patch_view_part` 主要给面板写回用；harness 也可以用它做小改动。
- 撤掉声明同样一句话：「把说明页的编辑都关掉」→ `interaction.declared = "off"`，或删掉零件上的 `edit`／`actions`。

**例 1：「让工作台说明里的段落和列表都能直接点着改字」**

```json
// upsert_view（先 resolve_view 读出，再合并）
{
  "name": "工作台说明",
  "reference": "view://workspace-doc",
  "interaction": { "click": "none", "select": "none", "drag": "none", "declared": "on" },
  "parts": [
    { "id": "doc", "type": "doc-block",
      "blocks": [
        { "id": "h1", "type": "heading", "text": "这是用文档块拼的说明页" },
        { "id": "p1", "type": "paragraph", "text": "对象仍在店里。",
          "edit": { "fields": ["text"], "commit": "blur", "multiline": true } },
        { "id": "l1", "type": "list",
          "items": [ { "id": "i1", "text": "类卡" }, { "id": "i2", "text": "序列卡" } ],
          "edit": { "fields": ["items[].text"] } }
      ] }
  ]
}
```

标题 `h1` 没写 `edit`，仍只读。`theme`／`layout`／`state` 不传，保持原值。

**例 2：「这几张文字卡加一个删除按钮，删之前问我一下；标题可以直接改」**

```json
{
  "name": "图文卡",
  "reference": "view://series-with-notes",
  "interaction": { "click": "none", "select": "multi", "drag": "none", "declared": "on" },
  "parts": [
    { "id": "s1", "type": "series-card", "seriesRef": "series://growth-a-exposure" },
    { "id": "n1", "type": "text-card", "title": "曝光说明", "body": "周末有一次投放。",
      "edit": { "fields": ["title"], "commit": "enter" },
      "actions": [
        { "id": "del", "label": "删除", "op": "remove-part", "confirm": "删掉这张文字卡？" }
      ] }
  ]
}
```

`series-card` 没有声明，不出现任何新入口；`select=multi` 照旧。

**例 3：「每张类卡上加个『标为完成』按钮，点了把对象状态改成 done」**（第二期，依赖 `set-ontology`）

```json
{
  "name": "增长账号卡",
  "reference": "view://growth-cards",
  "bind": { "class": "增长账号" },
  "interaction": { "click": "open", "select": "none", "drag": "none", "declared": "on" },
  "parts": [
    { "id": "card", "type": "card-slot",
      "slots": { "title": "name", "body": "desc", "status": "tasks" },
      "actions": [
        { "id": "done", "label": "标为完成", "op": "set-ontology", "target": "object",
          "args": { "key": "status", "value": "done" } }
      ] }
  ]
}
```

单个 `card-slot` 是模板时，动作作用于每一格各自绑定的对象。

**harness 侧约束（需要时补进 SKILL.md，本稿不改）**

- 只写白名单内的字段和 `op`；用户要表外的能力，如实回复不支持，不硬凑。
- 写 `doc-block` 声明时给块补稳定 `id`，已有 `id` 不改。
- 用户没提到的零件不加声明；不要「顺手」把整张 View 都变成可编辑。

---

## 8. 与现有能力的关系

| 现有能力 | 关系 |
|---|---|
| `click: open` | 不变。零件同时有 `click: open` 和 `edit` 时，点有声明的字段进入改字，点卡片其它位置照常跳转（待定，见 §10） |
| `select` | 不变，仍写 `state.selection`。`text-card` 现在「直接点选」，与点字改字冲突时的规则待定（见 §10） |
| `drag: board-column` | 不变，仍写 `ontology.status`。`reorder` 是零件内部重排，跟看板换列不是一回事，不复用 `drag` 键 |
| `state`（`selection`／`expanded`／`hiddenSeries`） | 不变。声明本身不放 `state`（它是定义，不是运行时态） |
| `theme`／`theme.surface`／`store.theme` | 不受影响。改字入口和按钮用现有令牌，在三套纸面上都要可读 |
| 未支持零件占位格 | 不出任何交互入口 |
| 业务页 Page（含七岗看板） | **第一期不读 Page 上的任何声明**，七岗看板保持只读。§12 写的「页内改字失焦写回、增删卡片」跟 §8 第 5 条一样是旧的写死行为，是否以后也改成声明另议 |
| 已有 View | 缺 `interaction.declared` 即 `off`，渲染与现在完全一致 |
| `create_view_from_utterance` | 不扩展；声明只走 harness + `upsert_view` |

**现有文档里是否改写待定的旧描述**（本稿不改）：

- `VIEW_PROTOCOL.md` §8 第 5 条：说明页页内改字、增删块、拖拽重排。
- `VIEW_PROTOCOL.md` §12：七岗看板页内改字、增删卡片。
- `SKILL.md` View 段末：「说明页可改已有块的文字，也可增删段落……」。
- `NL_VIEWS.md`：「在七岗看板上加一个岗位……页内可改字、增删卡片」。

---

## 9. 第一期范围与不做

### 第一期做

目标：打通「声明 → 面板出现 → 写回店 → 刷新还在」一条闭环。

1. 协议：按选定的拆法（§5.2）落 `interaction.declared` 和零件级 `edit`／`actions`。
2. 零件只接两种：`text-card`（`title`／`body`）和 `doc-block`（块 `text`、列表项 `text`）。
3. 动作只接：`remove-part`、`remove-block`、`append-item`、`remove-item`。
4. 写回按选定的 §5.4 方案。
5. 样例两张：
   - `view://workspace-doc`：段落和列表可改字，列表有「加一项」，段落有「删除」；标题不声明，证明「不声明就只读」。
   - 一张含 `text-card` 的 canvas：一张卡声明了改字和删除，旁边的 `series-card`／未声明的 `text-card` 保持只读。
6. 文档：`SKILL.md`／`NL_VIEWS.md` 补「怎么声明」的例句（定稿后再改）。

### 第一期验收

- 店里没有声明的 View：面板上看不到任何新入口，DOM 中也没有可编辑属性。
- harness 说完例 1 那句话，刷新后段落可点改；失焦后再刷新，文字还在，店里只变了这一处。
- 点「删除」有确认，确认后店里少了这一块；`theme`／`layout`／`state`／其它块不变。
- `interaction.declared` 改成 `off` 后，所有入口消失，内容不变。
- 写了未知 `op` 或白名单外字段：该项不出现，零件其余部分照常渲染，不报错、不整页挂掉。
- 面板写回与 harness 并发 `upsert_view`：店仍是合法 JSON，不出现半写状态（沿用 §11 店锁）。若选 W2，未声明字段的写入被店拒绝。
- 七岗看板及其它 Page 行为不变。

### 第一期不做

- `card-slot`／`tree` 改字，`set-ontology`／`set-state`／`delete-artifact` 等动 Artifact 的动作。
- 开放动作（§6.2 乙、丙）——即使选了，也放第二期。
- 重排（§6.3），除非选定 R1／R2 并要求第一期做。
- `insert-block`、`duplicate-part`。
- Page 上的声明。
- 权限、多人、改动历史、撤销。

---

## 10. 开放问题（待定）

1. **声明放哪**（§5.2）：A 全在 View 级／B 全在零件级／C 零件级 + View 级总开关。
2. **总开关键名与取值**：`interaction.declared: "on"|"off"`／`interaction.edit: "declared"|"none"`／不要总开关（有声明即生效）。
3. **写回路径**（§5.4）：W1 整份 `parts`／W2 新增 `patch_view_part` 窄接口并在店里校验／W3 整份 `parts` + 店比对校验。
4. **封闭 vs 开放动作**（§6.2）：只要甲／甲 + 乙（白名单 MCP 调用）／甲 + 丙（派发给 harness）／甲 + 乙 + 丙。
5. **乙的工具白名单**（若选乙）：只放 `attach_ontology`、`update_view_state`／再加 `upsert_artifact`／再加 `delete_artifact`。
6. **破坏性动作的确认**：所有 `remove-*`／`delete-*` 强制确认／只在声明了 `confirm` 时确认／`remove-item` 免确认，其它强制。
7. **重排**（§6.3）：R1 声明拖拽／R2 上下移动作／R3 第一期不做。
8. **改字与点选、跳转冲突**：点有声明的字段即进入改字，选中只靠复选框／双击才进入改字，单击仍是选中或跳转／悬停出一个小「改」入口，点它才进入改字。
9. **入口何时可见**：悬停才出（`show: hover` 为缺省）／始终可见／由 View 级一个键统一控制。
10. **空文字**：允许写成空串／清空等于删除该块或项／清空直接拒绝并回到原值。
11. **列表项形状**：允许字符串与 `{id, text}` 混用，按位置指认／要求要声明交互的列表全部改成 `{id, text}`。
12. **面板写回要不要留痕**：不留／在被改的零件上记 `updatedBy: "panel"` 和时间，便于 harness 下一轮知道用户在面板上改过。
13. **Page 何时跟进**：本需求只管 View／以后 Page 用同一套字段，七岗看板的旧编辑行为一并改成声明／Page 永远只读。
14. **旧文档的写死描述**（§8 列出的四处）：定稿后一起改成「需声明」／先标注「已移除」，等第一期上线再改／暂不动。

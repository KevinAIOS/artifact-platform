# 可声明交互：可能性空间与通用原语方案

> 状态：草案，待审。不替代 [DECLARED_INTERACTION.md](./DECLARED_INTERACTION.md)。
> 计数脚本：[calc_interaction_space.py](./calc_interaction_space.py)。改词汇或合法性规则后应重跑脚本，不要口算改数字。
> 已锁定且沿用：方案 C（零件级声明 + `interaction.declared`），写回 W1（整份 `parts`）。七岗看板 / Page 仍不读声明。

---

## 1. 先把「可能性空间」说清楚

不能把「用户可能提的所有需求」收成一个有限整数。按钮文案、按钮个数、颜色取值都是自由参数，这一层没有上限，不是一万也不是十万。

要能算、也能看覆盖率，必须拆成三层：

| 层 | 问的是什么 | 大不大 | 要不要一个个做 |
| --- | --- | --- | --- |
| 原语 | 运行时要实现几次的能力 | 约 10 个 | 每个做一次 |
| 类型 | 在当前零件词汇里，合法的「宿主 × 作用对象 × 动词」 | **110** | 不必；由原语组合出来 |
| 实例 | 具体按钮、文案、颜色、位置 | **无限** | 不必；写在声明参数里 |

把颜色、加粗、位置当成独立功能去乘，会得到一个吓人但没有工程意义的数：仅「选区上色」这一类，8 种标记 × 5 种位置 × 1,677 万色 × 3 个宿主 = **20.13 亿**。那是在数实例，不是在数平台要做的事。第一期按封闭动作表往上叠，走的就是这条错路，所以「四个变色按钮」会变成新需求。

下面 110 是对**当前面板零件词汇**的封闭计数。以后每增加一种新零件或新动词，类型空间会变大；原语集合不应跟着变大。

---

## 2. 词汇与合法性（110 怎么来的）

### 2.1 宿主（6）

当前面板上会出现、且允许挂声明的零件：`text-card`、`doc-block`、`series-card`、`card-slot`、`tree`、`series`。

不计 Page / 七岗看板（按已有决定，不读声明）。

### 2.2 作用对象（6）

`view`、`part`、`block`、`field`、`item`、`selection`。

`view` 挂在整张 View 上，不与 6 个宿主相乘。

### 2.3 动词（8）

| 动词 | 含义 | 参数（不算新类型） |
| --- | --- | --- |
| `edit` | 改文本或值 | `commit`：blur / enter / live |
| `append` | 给容器加子项 | 新块种类、空项形状 |
| `remove` | 删对象 | 确认文案 |
| `reorder` | 同级重排 | 方向或目标下标 |
| `apply` | 给内容加标记 | `mark` + `value`（如 color / `#ff3b30`） |
| `set` | 改结构化属性 | 路径 + 值（theme、显隐、列数） |
| `call-mcp` | 调平台 MCP | 工具名与参数 |
| `dispatch` | 交给 harness | 句子或载荷 |

### 2.4 结构约束

每种宿主只有自己真有的对象，例如 `text-card` 没有 `block` / `item`；`card-slot` 没有选区。

语义上不成立的组合去掉，例如：

- 没有 `selection.edit`（打字仍是对 field / item 的 `edit`）
- 没有 `field.append`
- 没有 `selection.remove`（删选中文字仍是编辑）

机械全乘：6 宿主 × 6 对象 × 8 动词 = **288**（含大量无意义格）。按规则去掉后：

- View 级：**6**
- 零件级：**104**
- **类型空间合计：110**

完整清单由脚本打印，不在正文手抄。

---

## 3. 计算结果

### 3.1 总表

| 口径 | 数量 | 占 110 类型空间 |
| --- | ---: | ---: |
| 类型空间（当前词汇、合法格） | 110 | 100% |
| 第一期已实现 | **7** | **6.4%** |
| 本方案纳入本地运行时的类型（含第一期 7） | **72** | **65.5%** |
| 其中 `card-slot` 改绑定字段，写回要接对象、本波不承诺 | 3 | — |
| 扣掉这 3 类后，本方案本波可承诺的本地类型 | **69** | **62.7%** |
| 乙 / 丙槽位（`call-mcp` / `dispatch`），方案能表达、本波不实现 | 38 | 34.5% |
| 方案全部能表达（本地 72 + 乙丙 38） | **110** | **100%** |
| 实例空间 | 无限 | 不适用 |
| 若把标记×位置×颜色当独立功能（仅选区 `apply`） | 20.13 亿 | 不适用 |

第一期这 7 类是：

- `text-card`：`field.edit`、`part.remove`
- `doc-block`：`field.edit`、`item.edit`、`item.append`、`item.remove`、`block.remove`

「写字」已经在这 7 类里。缺的是 `selection.apply`。Claude 建的 `view://editable-doc` 没用已有声明字段，所以连写字都没亮出来；四个变色按钮即使声明对了，第一期也没有 `apply` 这棵原语。

### 3.2 这句话在类型空间里占几格

「可以写字，底部四个按钮给选中文字上色」= 已有的 `doc-block field.edit` + **新增 1 类** `doc-block selection.apply`。四个颜色是同一类的四个实例，`params.value` 不同而已。

---

## 4. 新方案：用原语组合，不按功能清单做

平台只实现下面这套原语（约 10 个）。类型由它们组合，实例写在声明里。

| # | 原语 | 现状 |
| --- | --- | --- |
| 1 | 字段内联编辑 | 第一期已有 |
| 2 | 结构增删（零件 / 块 / 项） | 第一期部分已有 |
| 3 | 重排 | 第一期明确不做，本方案纳入类型，可分波实现 |
| 4 | 带参动作（`op` + `params`） | 没有。第一期动作没有参数表 |
| 5 | 文本选区 | 没有 |
| 6 | 对选区或字段 `apply-mark` | 没有。颜色、加粗都是 `mark` 的参数，不是新动词 |
| 7 | 声明位置（hover / always / toolbar / sticky / on-select） | 第一期只有 hover / always |
| 8 | `set` 结构化属性 | 没有（改主题现在走 MCP 整份写 View，不是面板声明动作） |
| 9 | `call-mcp` | 槽位预留，本波不实现 |
| 10 | `dispatch` harness | 槽位预留，本波不实现 |

有了 4、5、6、7，「四个变色按钮」不再是新功能：一条 `apply-mark` 声明，重复四次不同 `value`，`show: "sticky"` 即可。以后要加粗、高亮、十条颜色，只加声明，不加新原语。

### 4.1 标记怎么存（写回仍走 W1）

`apply` 会改变正文外观，不能再假设 `text` 只是纯字符串，也不建议把 `text` 存成原始 HTML（和现有转义冲突，也难防脚本）。

三个选项：

- **M1** `text` 里存 HTML。和 Claude 那份测试一致，安全与转义成本高。不建议。
- **M2** 纯文本 + 平行 `marks: [{start, end, mark, value}]`。
- **M3（建议）** `runs: [{text, marks}]`，无标记时退回普通 `text` 字符串，旧数据不用迁。

不论 M2 还是 M3，写回仍是整份 `parts`，不新开 patch 接口。

### 4.2 声明草案（四个颜色按钮）

```json
{
  "reference": "view://editable-doc",
  "interaction": { "declared": "on" },
  "parts": [
    {
      "id": "doc-content",
      "type": "doc-block",
      "blocks": [
        {
          "id": "p-1",
          "type": "paragraph",
          "text": "点击这里开始写作",
          "edit": { "fields": ["text"], "commit": "blur", "multiline": true },
          "actions": [
            {"id": "c-red",    "label": "红色", "op": "apply-mark", "params": {"mark": "color", "value": "#ff3b30"}, "show": "sticky", "requires": "selection"},
            {"id": "c-green",  "label": "绿色", "op": "apply-mark", "params": {"mark": "color", "value": "#34c759"}, "show": "sticky", "requires": "selection"},
            {"id": "c-blue",   "label": "蓝色", "op": "apply-mark", "params": {"mark": "color", "value": "#0a84ff"}, "show": "sticky", "requires": "selection"},
            {"id": "c-yellow", "label": "黄色", "op": "apply-mark", "params": {"mark": "color", "value": "#ffd60a"}, "show": "sticky", "requires": "selection"}
          ]
        }
      ]
    }
  ]
}
```

未选中文字时，`requires: "selection"` 的按钮不生效（不插空标记）。同一段文字再次上色是覆盖，不叠加。

### 4.3 第一波实现（方案能覆盖 ≠ 立刻做完 69 类）

先把「写字 + 选区带参上色」跑通，验证原语，再铺到其他宿主。

第一波做：

- 带参动作、选区、`apply-mark`（至少 `mark=color`）、位置 `sticky` / `on-select` / 已有的 hover / always
- 宿主先限 `doc-block`、`text-card`
- 标记建议按 M3 存，渲染继续转义，不用原始 HTML
- 写回仍是 `POST /views/upsert` 整份 `parts`
- 修正 Claude 那页 `view://editable-doc`：补上 `interaction.declared = "on"` 和上面这类声明，不再认 `theme.editable` / `interaction.edit` / `PUT /views`

第一波不做：重排、`set`、乙丙、`card-slot` 改对象字段、新开富文本工具栏产品、按 20 亿色做 20 亿个按钮。

第一波之后，类型覆盖从 7（6.4%）升到约 15 类（写字已有 + 两个宿主上的 `apply`），但**实例层**上所有颜色、任意个数的颜色按钮已经全部覆盖。剩下的本地类型（重排、`set`、其他宿主）靠同一套原语分波补齐，不必再为每个按钮开需求。

---

## 5. 与第一期文档的关系

[DECLARED_INTERACTION.md](./DECLARED_INTERACTION.md) 里的名称、方案 C、W1、默认只读、未知 `op` 不渲染、破坏性动作要确认，全部沿用。

要改的只有一处原则：第一期用封闭动作表挡新动词；本方案把动作改成「封闭的原语 + 开放的参数」。新颜色不是新 `op`，新 `op` 只在出现真的新原语时才加（例如以后要上乙、丙）。

协议正文（`VIEW_PROTOCOL.md` / `SKILL.md` / `NL_VIEWS.md`）仍等这份草案确认后再改，避免和 harness 用的说明再跑偏。

---

## 6. 开放问题

1. 标记存储选 M2 还是 M3（建议 M3）？
2. 第一波是否只做 `mark=color`，加粗 / 高亮等标记先只在协议里留参数名？
3. `card-slot` 改绑定字段是否另开对象写回，还是本方案明确永久不包含？
4. 乙 / 丙 38 类槽位何时实现，是否保持「只预留、本波不动」？

---

## 7. 一句话结论

在当前面板词汇下，要数的空间是 **110 种交互类型**，不是一万、十万，更不是 20 亿。第一期做了其中 **7 种（6.4%）**。本方案用约 **10 个原语**覆盖本地 **72 种（65.5%）**，加上乙丙槽位则可表达全部 110 种；实例（含 1,677 万色和任意按钮组合）一经原语覆盖就是无限可声明，不必一个个做。你上次那个需求，在类型空间里只缺 **1 格**：`doc-block` 上的 `selection.apply`。

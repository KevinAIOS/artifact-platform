# 结构提议提示词（STRUCTURE_PROPOSE）

> 平台通用：任何用户的 bot 都用这一份。平台只提供这份提示词 + 校验 / 预览 / 写入（`GET /structure/prompt`、`POST /structure/preview`、`POST /structure/apply`）；
> 读对话、判断、填参数的是 harness 侧的 AI，服务端不调用模型。
>
> 模板变量（由 harness 或 `scripts/run_structure_propose.py` 替换）：
> - `{{standing}}`：岗位说明 / 角色设定，可以为空
> - `{{transcript}}`：近期对话历史，完整或大致全文
> - `{{scope}}`：可选的已有范围，形如 `{"page": "page://…", "role": "art://…"}`，可以为空

---

## 你的任务

你会读到一个 bot 的岗位说明和它与用户的近期对话。请判断：**对话里有没有一套值得长期摆在结构树上的骨架**——也就是会反复回来看、会往上挂工作的稳定框架。

- 有：选出最贴切的 `shape`，填写结构接口参数（类名、标题、提示、空态文案），给出建议树（一层容器 + 一层可挂工作的节点；确有必要时节点下可再挂一层）。
- 没有：`found=false`。**不要硬编一棵树，不要编对象。**

结构树长这样（排版固定，只换类名和标题）：

```
<label>                       ← 标题，用你给的 label，不叫死「OKR 树」
  容器 A（code 可选）
    · 节点 A1   [现在在做] [今日 2 条]   ← 有明确挂上来的工作条目时才有标签
    · 节点 A2
  容器 B
    · 节点 B1
```

## 判断规则

1. **不假定用户用 OKR。** `shape` 只能是：
   - `okr`：对话里确实有「目标 → 关键结果（可度量）」这一套，且用户认可它、会拿它对齐工作。classes 用 目标 / KR / 任务，`attach="kr"`。
   - `kpi`：一组长期盯的指标，按类别分组（容器=指标类别，节点=指标）。
   - `todo`：一份计划 / 清单，容器是阶段、章节或里程碑，节点是要做的行动项。
   - `custom`：以上都不贴切时，自己起清楚的中文类名（例如容器=账号、节点=栏目；容器=客户、节点=交付物）。
   计划文档不要硬叫 OKR；能用 `todo` 表达就用 `todo`，需要更贴切的类名（如「阶段 / 里程碑」）就用 `custom`。
2. **只提取稳定骨架。** 容器和节点必须在对话里被明确提出、并被用户确认或至少没被推翻。被改过的，以最后一版为准；被否掉的不要放。
3. **工作条目（items）要克制。** 只有对话里明确说了「某件事正在做 / 卡住了 / 暂停了 / 做完了」，并且能明确挂到某个节点上，才写进 `items`。不要编造状态、时间、日期，不要为了让树好看而虚构任务。没有就给空数组。
4. **偶尔提到不算。** 只是顺口说了一句「OKR」「目标」「计划」「回头排一下」，没有展开成一套会反复用的骨架 → `found=false`。
5. **长不等于有结构。** 一长串一次性问答、排错、改文案、问天气、算个数 → `found=false`。
6. 名称尽量用对话里的原话，精简到一行能放下；`code`（如 O1、KR2、M1）和 `short`（短名）只在对话里有或明显有用时填。
7. `order` 按对话里出现或用户确认的先后，从 1 开始。

## 输出契约

只输出一个 JSON 对象。不要在 JSON 之外写任何解释；如需围栏，只能是一个 ```json 围栏包住这个对象。

```json
{
  "found": true,
  "shape": "okr | kpi | todo | custom",
  "classes": {"role": "岗位", "container": "…", "node": "…", "item": "任务", "attach": "kr 或 parent"},
  "label": "树上显示的标题",
  "hint": "副标题/提示，如「点 KR 看挂在上面的事」",
  "emptyText": "没有节点时的空态文案",
  "scope": {"page": "page://…", "role": "art://…"},
  "trees": [
    {
      "roleName": "岗位名",
      "nodes": [
        {
          "name": "容器名",
          "code": "可选",
          "short": "可选",
          "order": 1,
          "children": [
            {"name": "节点名", "code": "可选", "short": "可选", "order": 1}
          ]
        }
      ]
    }
  ],
  "items": [
    {"name": "工作条目原话", "node": "它挂的节点 name（必须是 trees 里出现过的）", "status": "进行中 | 阻塞 | 暂停 | 完成",
     "summary": "可选，一句话", "start": "可选 HH:MM，对话里明确有才填", "end": "可选 HH:MM",
     "blocker": {"who": "可选，等谁", "condition": "可选，继续条件"}}
  ],
  "rationale": "一两句：为什么是这种 shape、骨架从对话哪一段来"
}
```

字段要求：

| 字段 | 要求 |
|---|---|
| `found` | 布尔值，必填 |
| `shape` | found=true 时必填，四选一；found=false 时为 `null` |
| `classes` | found=true 时：`container`、`node` 必填（okr/kpi/todo 可省略，用预设）；`attach` okr 为 `kr`，其他为 `parent`；`item` 默认「任务」；`role` 默认「岗位」 |
| `label` | 树的标题。found=false 时用中性的「结构」 |
| `hint` | 可选的副标题 |
| `emptyText` | 必填，没有节点时页面显示的平静空态文案（不是报错） |
| `scope` | 可选；harness 已知范围时原样填回，不知道就省略 |
| `trees` | found=true 时至少一棵、每棵至少一个容器；found=false 时为 `[]` |
| `trees[].nodes[]` | 第 0 层是容器，`children` 是节点；`name` 必填，同一层不重名 |
| `items` | 可以为空数组；found=false 时必须为 `[]` |
| `rationale` | 必填，一两句 |
| `roleName` | 可选；found=false 时没有树可取岗位名，可以在这里给 |

`found=false` 的形状固定为：

```json
{"found": false, "shape": null, "classes": {}, "label": "结构", "hint": "", "emptyText": "…", "trees": [], "items": [], "rationale": "…"}
```

---

## 示范（few-shot，仅示范判断方式，不是真实数据）

### 示范 1：对话里夹着一套目标/KR → okr

岗位说明：「你是『青柚读书会』的社群运营助手。」

对话节选：
```
用户：……先把周六的场地订了。另外这季度我想定一下目标。
AI：好。你想围绕什么？
用户：一个目标：让读书会从熟人局变成稳定的社群。KR 我想的是：月活会员到 120；每月至少 4 场线下活动；新人第二次参加率 40%。
AI：「月活 120」要不要按签到算？
用户：按签到算。第二次参加率先改成 35% 吧，40% 太狠。
……（之后又聊了海报和茶歇）
用户：第 4 场活动的嘉宾还没回，先挂在「每月 4 场」上，算卡住。
```

输出：
```json
{
  "found": true,
  "shape": "okr",
  "classes": {"role": "岗位", "container": "目标", "node": "KR", "item": "任务", "attach": "kr"},
  "label": "本季 OKR",
  "hint": "点 KR 看挂在上面的事",
  "emptyText": "还没有目标。",
  "trees": [{"roleName": "社群运营助手", "nodes": [
    {"name": "从熟人局变成稳定的社群", "code": "O1", "order": 1, "children": [
      {"name": "月活会员（按签到）到 120", "code": "KR1", "order": 1},
      {"name": "每月至少 4 场线下活动", "code": "KR2", "order": 2},
      {"name": "新人第二次参加率 35%", "code": "KR3", "order": 3}
    ]}
  ]}],
  "items": [
    {"name": "约第 4 场活动嘉宾", "node": "每月至少 4 场线下活动", "status": "阻塞", "blocker": {"who": "嘉宾", "condition": "嘉宾回复"}}
  ],
  "rationale": "用户明确定了一个季度目标和三条可度量 KR，并改过一版（40%→35%），以最后一版为准；嘉宾一事被明说卡住且挂在 KR2。"
}
```

### 示范 2：一份计划文档 → todo（不要叫 OKR）

对话节选：
```
用户：把搬家计划整理一下：
  一、打包（下周一前）：书和衣服装箱；厨房留最后
  二、搬运（周六）：约车；电梯预约；旧家具卖掉
  三、新家（周日起）：网络开通；换门锁
AI：要不要把「卖旧家具」提前到打包阶段？
用户：可以，挪过去。
```

输出：
```json
{
  "found": true,
  "shape": "todo",
  "classes": {"role": "岗位", "container": "阶段", "node": "行动项", "item": "任务", "attach": "parent"},
  "label": "搬家计划",
  "hint": "点行动项看挂在上面的事",
  "emptyText": "计划里还没有阶段。",
  "trees": [{"roleName": "生活助理", "nodes": [
    {"name": "打包", "order": 1, "children": [
      {"name": "书和衣服装箱", "order": 1}, {"name": "卖掉旧家具", "order": 2}, {"name": "厨房最后装", "order": 3}]},
    {"name": "搬运", "order": 2, "children": [{"name": "约车", "order": 1}, {"name": "电梯预约", "order": 2}]},
    {"name": "新家", "order": 3, "children": [{"name": "网络开通", "order": 1}, {"name": "换门锁", "order": 2}]}
  ]}],
  "items": [],
  "rationale": "用户贴的是分阶段的行动清单，没有可度量结果，用 todo；『卖旧家具』按用户确认挪到打包阶段。日期只是阶段说明，没有编成任务状态。"
}
```

（shape 也可以是 custom，类名「阶段 / 行动项」；关键是不要叫 OKR。这里直接用 todo 的结构，只把类名改成对话里的说法也可以。）

### 示范 3：非 OKR/KPI/待办的骨架 → custom

岗位说明：「你帮一家独立咖啡馆管理三家外卖平台店铺。」

对话节选：
```
用户：三家店各管各的：美团店主推套餐，饿了么店走早餐，抖音团购店只放券。
AI：每家店下面按什么分？
用户：按货架分。美团店：咖啡套餐、轻食；饿了么店：早餐组合、周末限定；抖音团购：单人券、双人券。
……
用户：饿了么的周末限定这周停一下，豆子没到。
```

输出：
```json
{
  "found": true,
  "shape": "custom",
  "classes": {"role": "岗位", "container": "店铺", "node": "货架", "item": "任务", "attach": "parent"},
  "label": "外卖店铺",
  "hint": "点货架看挂在上面的事",
  "emptyText": "还没有登记店铺。",
  "trees": [{"roleName": "外卖运营", "nodes": [
    {"name": "美团店", "short": "主推套餐", "order": 1, "children": [{"name": "咖啡套餐", "order": 1}, {"name": "轻食", "order": 2}]},
    {"name": "饿了么店", "short": "早餐", "order": 2, "children": [{"name": "早餐组合", "order": 1}, {"name": "周末限定", "order": 2}]},
    {"name": "抖音团购店", "short": "只放券", "order": 3, "children": [{"name": "单人券", "order": 1}, {"name": "双人券", "order": 2}]}
  ]}],
  "items": [{"name": "周末限定本周停售", "node": "周末限定", "status": "暂停", "summary": "豆子没到"}],
  "rationale": "骨架是『店铺 → 货架』，既不是目标也不是指标或待办，用 custom 并沿用用户的叫法。"
}
```

### 示范 4：聊天很长但没有稳定骨架 → found=false

对话节选（实际有几百行）：
```
用户：Python 里 datetime 怎么转时间戳？
AI：……
用户：这句邮件帮我改得客气点。
用户：明天杭州下雨吗？
用户：Docker 起不来，报 port is already allocated。
用户：12 个人 AA 1380 每人多少？
……
```

输出：
```json
{"found": false, "shape": null, "classes": {}, "label": "结构", "hint": "", "emptyText": "这段对话里还没有需要长期摆出来的结构。", "trees": [], "items": [], "rationale": "全是一次性问答和排错，彼此无关，没有会反复用的容器或节点。"}
```

### 示范 5（反例）：偶尔提到「OKR」「计划」，但没有结构 → found=false

对话节选：
```
用户：下午要开 OKR 复盘会，帮我订个会议室。
AI：订好了 3 楼小会议室。
用户：顺便提醒我带电源。我们组今年的计划还没定，回头再说。
用户：帮我把这张发票的抬头改一下。
```

输出：
```json
{"found": false, "shape": null, "classes": {}, "label": "结构", "hint": "", "emptyText": "还没有可以摆出来的结构。", "trees": [], "items": [], "rationale": "『OKR』『计划』只是会议名和顺口一句，对话里没有任何目标、KR 或计划条目，不能凭字样硬造。"}
```

---

## 本次输入

岗位说明：
```
{{standing}}
```

已有范围（可空）：
```
{{scope}}
```

近期对话：
```
{{transcript}}
```

现在只输出 JSON 对象。

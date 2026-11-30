# 可声明交互：底座烟测

这份文件是**开发者侧的测试需求**，用来探测平台底座能不能撑住不同声明。它不是平台需求，也不等于某一份 View 的产品规格。

测试只许问：开发者用已有原语声明之后，面板是否按声明工作。测试不许要求平台为某一条用例改协议、加特例字段，或实现测试自己发明的契约。先前那份「可写文档 + 四个颜色按钮 + `theme.editable` + `PUT /views` + 正文里写 HTML」是另一套契约，平台没有承诺，本烟测也不检验、更不倒逼实现。

写回仍按已定的 W1：`POST /views/upsert`。默认不声明则没有编辑壳。七岗看板不在本测试范围内。

## 覆盖原则

用例要摊在类型空间里，不要挤在「同一份文档上的颜色按钮」附近。下面每一条换一个宿主、对象或动词；同一 View 不复用到下一条。

当前类型空间在 `DECLARED_INTERACTION_SPACE.md`：有效组合 110。本轮抽 12 个相距较远的点，加上一条写回契约。不声称覆盖全部 110。

## 用例

| 编号 | 空间位置（宿主 × 对象 × 动词） | 开发者声明了什么 | 平台应提供的底座 | 不要求 |
| --- | --- | --- | --- | --- |
| S-01 | doc-block × field × edit | 一份只有 `edit`、没有任何 `actions` 的文档 | 可以直接点着改字并写回；页面上没有声明按钮 | 不要求内置工具条或颜色按钮 |
| S-02 | doc-block × field × edit（空文档） | 同上，另有「删掉这段」 | 两段都删光之后，不用按「加一段」，仍能接着写，并写回新段 | 不要求删光后只剩一句「暂无说明」 |
| S-03 | （声明关闭） | 零件里写了 `edit` / `actions`，但 `interaction.declared` 不是 `on` | 这块 View 不出现可改区和声明按钮 | 不要求其它 View 一起关掉 |
| S-04 | text-card × field × edit | 画布上的文字卡改标题和正文 | 点标题、正文可改并写回 | 不要求这张卡带颜色或文档工具 |
| S-05 | series-card × part × set | 序列卡上「标题变蓝」：`set` + `theme.titleColor` | 点击后该零件标题色写回 | 不要求改序列对象本身的名字或数据 |
| S-06 | doc-block × selection × apply | 只有一枚「斜体」，选区 + `apply-mark` | 先选字再点，标记按 M3 `runs` 写回 | 不要求四色工具条、不要求正文存 HTML |
| S-07 | tree × item × edit | 树的 `part.nodes` 里改节点名 | 点节点名称可改并写回 `nodes` | 不要求改本体树上的 Artifact |
| S-08 | view × view × set | View 级「换成米白底」：`set` + `theme.surface` | 点击后该 View 的 `theme.surface` 写回为 `ivory` | 不要求改整页 `store.theme` |
| S-09 | view × part × append | View 级「加一张文字卡」，并带上 `edit` | 点击后 `parts` 多一张可写文字卡 | 不要求自动长出序列卡或对象卡 |
| S-10 | doc-block × block × reorder | 两段文字，声明了上移／下移 | 点「下移」后两段顺序写回 | 不要求自由画布拖拽 |
| S-11 | （未知声明） | `op: "paint-magic"`，以及一个不认识的 `edit.fields` | 正文仍渲染；不出现这个按钮；不认识的字段不能改 | 不要求报错打断整页 |
| S-12 | card-slot × field × edit（边界） | 对象卡槽上声明改标题字段 | 槽里**不出现**可改区；绑定的 Artifact 不被改写 | 不要求、也不应为此补「对象字段写回」才能算通过 |
| S-13 | 写回契约 | 任一成功的声明写回 | 请求是 `POST /views/upsert`；`PUT /views` 仍是未提供（501） | 不要求实现 `PUT /views` |

## 怎么跑

在隔离店里跑，不要指向本机或默认的 `store.json`。

```bash
node scripts/run_declared_interaction_smoke.mjs
```

需要 `puppeteer-core`（`npm install puppeteer-core`，或用 `PUPPETEER_MODULE` 指向它）和 Chrome（`CHROME_PATH` 可覆盖）。

脚本会自己起临时 API（18770）和静态页（18766），用完关掉。结果写到该次临时目录的 `results.json`，并打印摘要。

## 判定

- 通过：声明给出的底座行为出现了，写回落在已有契约上。
- 失败：声明了应收的底座却没有，或写到了不该写的对象。
- 本测试失败时，先问底座是否缺原语，再决定是否补原语。不要为了让某一条变绿去加测试发明的字段或接口。

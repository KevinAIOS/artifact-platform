/* 七岗演示数据：只作迁移来源（artifact-platform/agent_board_seed.py 读它写进临时店），页面不再加载。 */
/*
 * 看板假数据（原型专用，没有任何后端或文件读取）。
 *
 * - O / KR 文案摘自《AIOS 七岗月度 OKR 汇总 2026-11》，不另起新目标。
 *   原文没有分 KR 的目标（Avery、Mia），code 留空，只写要点。
 * - 工作项和时间全部是编的，用来演示「今天上午」的样子。
 * - 灯只来自 reviewLog 最后一条的审查记录，岗位不能自评。
 *
 * 工作项字段：
 *   status   done 完成 | doing 进行中 | blocked 阻塞等待
 *   end      null 表示持续到「现在」
 *   kr       本岗 objectives 里某条 KR 的 id（每条工作项必须挂）
 *   blocker  仅 blocked：{ who 等谁, condition 什么条件满足就继续 }
 * 岗位字段：
 *   idleFrom 从这个时间起没有任何工作项（红灯空转）
 */
window.BOARD = {
  dateLabel: '2026-11-04 周三 · 美东',
  now: '12:14',
  axis: { start: '09:00', end: '12:30' },
  lastReviewAt: '12:10',
  manager: '负责人',

  roles: [
    {
      id: 'avery',
      name: 'Avery',
      title: '产品',
      lamp: 'green',
      objectives: [
        {
          code: 'O1', short: '十方向证伪', title: '十方向并行五步法证伪',
          krs: [
            { id: 'o1-sheets', code: '', title: '月底交出十张进度表' },
            { id: 'o1-bar', code: '', title: '十里跑出三：各方向达到真用户、周活、留存和真实付费标准', short: '十里跑出三' },
          ],
        },
        {
          code: 'O2', short: '战略与技术卡点', title: '产品战略与技术卡点',
          krs: [
            { id: 'o2-strategy', code: '', title: '从产品视角审技术限制，持续更新产品战略', short: '持续更新产品战略' },
            { id: 'o2-sync', code: '', title: '每周与 Leo 同步卡点' },
          ],
        },
        {
          code: 'O3', short: '真用户反馈迭代', title: '真用户反馈迭代',
          krs: [
            { id: 'o3-riley', code: '', title: '与 Riley 协作，用真用户反馈迭代产品', short: '与 Riley 协作迭代' },
          ],
        },
      ],
      items: [
        {
          id: 'a1', title: '写十方向假设卡', start: '09:02', end: '09:50', status: 'done', kr: 'o1-sheets',
          summary: '给十个方向各写一张假设卡，写清什么现象算证伪。',
          result: '十张假设卡写完，进入进度表',
        },
        {
          id: 'a2', title: '向 Leo 同步技术卡点', start: '09:55', end: '11:28', status: 'done', kr: 'o2-sync',
          summary: '把十方向用到的技术前提列成卡点清单交给 Leo，等护栏回流。',
          result: 'Leo 收下清单，11:26 护栏回流',
        },
        {
          id: 'a3', title: '把十方向草案并入 Leo 的技术护栏', start: '11:30', end: null, status: 'doing', kr: 'o1-sheets',
          summary: '逐个方向对照护栏，标出哪些方向的前提要改。',
          result: '进行中',
        },
      ],
      reviewLog: [
        { at: '09:05', from: null, to: 'green', basis: '9:02 开始写假设卡，挂 O1' },
        { at: '12:10', from: 'green', to: 'green', basis: '复核：11:30 起在并入技术护栏' },
      ],
    },

    {
      id: 'leo',
      name: 'Leo',
      title: '技术',
      lamp: 'green',
      objectives: [
        {
          code: '平台 KR', short: '', title: '现实体验准时正确发生；Experience 可装可跑；办事可托付；可扩展',
          krs: [
            { id: 'p-kr1', code: 'KR1', title: '接收成功延迟 p50／p95 目标 <2.5s', short: '现实体验延迟 <2.5s' },
            { id: 'p-kr2', code: 'KR2', title: '安装 · 授权 · 可运行闭环' },
            { id: 'p-kr3', code: 'KR3', title: '后台交办终态（成功率／终态可观测）', short: '后台交办终态' },
            { id: 'p-kr4', code: 'KR4', title: '跨平台／HAL' },
            { id: 'p-kr5', code: 'KR5', title: 'Console 最短路径（与 Kai 交付联动）', short: 'Console 最短路径' },
          ],
        },
        {
          code: '九条核心模块', short: '', title: '',
          krs: [
            { id: 'm1', code: 'M1', title: 'Reality Runtime' },
            { id: 'm2', code: 'M2', title: '实时观察器' },
            { id: 'm3', code: 'M3', title: '订阅执行窗口／执行脑' },
            { id: 'm4', code: 'M4', title: 'Agent Runtime' },
            { id: 'm5', code: 'M5', title: 'Harness' },
            { id: 'm6', code: 'M6', title: 'Experience 包安装运行' },
            { id: 'm7', code: 'M7', title: '后台助手' },
            { id: 'm8', code: 'M8', title: 'Mini App Runtime／HAL' },
            { id: 'm9', code: 'M9', title: '开源与开发者生态（归 Kai）' },
          ],
        },
      ],
      items: [
        {
          id: 'l1', title: '立接收成功延迟的基线采集点', start: '09:05', end: '10:05', status: 'done', kr: 'p-kr1',
          summary: '先把采集点立起来，拿到本机基线。',
          result: '采集点已立；还没有达标结论',
        },
        {
          id: 'l2', title: '写十方向技术护栏并回流 Avery', start: '10:10', end: '11:26', status: 'done', kr: 'p-kr2',
          summary: '针对 Avery 的卡点清单，逐条写明放行、不放行或本机可复现。',
          result: '护栏已回流 Avery',
        },
        {
          id: 'l3', title: '跑通 Experience 安装路径', start: '11:32', end: null, status: 'doing', kr: 'm6',
          summary: '按安装、授权、运行的顺序走一遍，记下每步能否复现。',
          result: '进行中',
        },
      ],
      reviewLog: [
        { at: '09:08', from: null, to: 'green', basis: '9:05 开始立采集点，挂平台 KR1' },
        { at: '12:10', from: 'green', to: 'green', basis: '复核：护栏已回流，11:32 起在跑安装路径' },
      ],
    },

    {
      id: 'riley',
      name: 'Riley',
      title: '市场',
      lamp: 'yellow',
      objectives: [
        {
          code: 'O1', short: '账号矩阵', title: '账号矩阵',
          krs: [
            { id: 'r1-1', code: 'KR1', title: '小红书账号注册上线，定位写清', short: '小红书账号上线' },
            { id: 'r1-2', code: 'KR2', title: '抖音账号注册上线，定位写清', short: '抖音账号上线' },
            { id: 'r1-3', code: 'KR3', title: '各号定位文档对齐五位负责人后定稿', short: '各号定位定稿' },
            { id: 'r1-4', code: 'KR4', title: '第一批内容发出去（发布须授权）', short: '第一批内容发出' },
          ],
        },
        {
          code: 'O2', short: '创始人 IP', title: '创始人 IP「现实计算」',
          krs: [
            { id: 'r2-1', code: 'KR1', title: '「现实计算」核心叙事可对外讲版本定稿', short: '「现实计算」叙事定稿' },
            { id: 'r2-2', code: 'KR2', title: '在账号矩阵上开始传播（发布须授权）', short: '矩阵上开始传播' },
            { id: 'r2-3', code: 'KR3', title: '拿到第一批反馈并回流相关岗位', short: '第一批反馈回流' },
          ],
        },
        {
          code: 'O3', short: '内容模板', title: '内容生产模板',
          krs: [
            { id: 'r3-1', code: 'KR1', title: '小红书内容模板 v0' },
            { id: 'r3-2', code: 'KR2', title: '抖音内容模板 v0' },
            { id: 'r3-3', code: 'KR3', title: '创始人 IP 内容模板 v0' },
            { id: 'r3-4', code: 'KR4', title: '五位负责人试用 → 收集意见 → 迭代一版', short: '试用并迭代一版' },
          ],
        },
      ],
      items: [
        {
          id: 'r1', title: '写各账号定位稿', start: '09:04', end: '09:38', status: 'done', kr: 'r1-3',
          summary: '写清小红书和抖音各自服务谁、讲什么，待五位负责人对齐。',
          result: '定位稿写完，待对齐',
        },
        {
          id: 'r2', title: '注册小红书账号', start: '09:38', end: null, status: 'blocked', kr: 'r1-1',
          summary: '注册路径已走到收验证码这一步，后面需要手机。',
          result: '阻塞',
          blocker: { who: '负责人', condition: '负责人提供手机收验证码' },
        },
        {
          id: 'r3', title: '写「现实计算」内部短卡', start: '09:46', end: null, status: 'doing', kr: 'r2-1',
          summary: '建号卡住期间并行做的内部短卡，写完交 Avery 测话术。',
          result: '进行中',
        },
      ],
      reviewLog: [
        { at: '09:08', from: null, to: 'green', basis: '9:04 开始写定位稿，挂 O1' },
        { at: '09:41', from: 'green', to: 'yellow', basis: '建号卡在验证码，等谁和继续条件已写清' },
        { at: '12:10', from: 'yellow', to: 'yellow', basis: '复核：验证码仍未提供；内部短卡在做' },
      ],
    },

    {
      id: 'kai',
      name: 'Kai',
      title: '开源',
      lamp: 'yellow',
      objectives: [
        {
          code: 'O1', short: '开源能力交付', title: '开源能力交付',
          krs: [
            { id: 'k1-1', code: 'KR1', title: '契约定稿 ＋ 公开／留云模块表校准', short: '契约与模块表校准' },
            { id: 'k1-2', code: 'KR2', title: 'SDK 第一版体验样例跑通', short: 'SDK 样例跑通' },
            { id: 'k1-3', code: 'KR3', title: 'MCP 或 skill 草案' },
            { id: 'k1-4', code: 'KR4', title: 'Console 上 API 最小路径验证', short: 'Console 最小路径验证' },
          ],
        },
        {
          code: 'O2', short: '真实开发者闭环', title: '真实开发者闭环',
          krs: [
            { id: 'k2-1', code: 'KR1', title: '建开发者群并拉真实开发者', short: '开发者群' },
            { id: 'k2-2', code: 'KR2', title: '有人基于 SDK／MCP／Console 真正做出 Experience', short: '真人做出 Experience' },
            { id: 'k2-3', code: 'KR3', title: '持续列出违反直觉的模块并给改法', short: '违反直觉的模块与改法' },
          ],
        },
      ],
      items: [
        {
          id: 'k1', title: '校准公开／留云模块表', start: '09:08', end: '10:12', status: 'done', kr: 'k1-1',
          summary: '逐个模块标明公开还是留云，写清理由。',
          result: '内部校准完成；公开动作仍须授权',
        },
        {
          id: 'k2', title: '安排真人试跑', start: '10:12', end: null, status: 'blocked', kr: 'k2-2',
          summary: '试跑清单已备好，还缺一位来走完整流程的人。',
          result: '阻塞',
          blocker: { who: '负责人', condition: '负责人定下试跑人选' },
        },
        {
          id: 'k3', title: '纸面预演试跑流程并记时', start: '10:20', end: null, status: 'doing', kr: 'k2-2',
          summary: '等人期间按清单纸面走一遍，记下每步用时。只算准备，不算真人跑通。',
          result: '进行中',
        },
      ],
      reviewLog: [
        { at: '09:12', from: null, to: 'green', basis: '9:08 开始校准模块表，挂 O1' },
        { at: '10:14', from: 'green', to: 'yellow', basis: '真人试跑缺人选，等谁和继续条件已写清' },
        { at: '12:10', from: 'yellow', to: 'yellow', basis: '复核：人选未定；纸面预演在做，不计为跑通' },
      ],
    },

    {
      id: 'alex',
      name: 'Alex',
      title: '人才',
      lamp: 'green',
      objectives: [
        {
          code: 'O1', short: '发现建池', title: '发现人才',
          krs: [
            { id: 'x1-1', code: 'KR1.1', title: '技术合伙人候选池建到 1000 人（来源可追溯）', short: '候选池建到 1000 人' },
            { id: 'x1-2', code: 'KR1.2', title: '建立并跑通持续更新机制', short: '持续更新机制' },
          ],
        },
        {
          code: 'O2', short: '匹配记分', title: '匹配',
          krs: [
            { id: 'x2-1', code: 'KR2.1', title: '记分卡分层：值得深挖、值得负责人认识', short: '记分卡分层' },
            { id: 'x2-2', code: 'KR2.2', title: '「卡点 → 人能解什么」映射覆盖 Leo 卡点清单', short: '卡点到人的映射' },
            { id: 'x2-3', code: 'KR2.3', title: '融资可用团队页定稿（事实／计划分栏）', short: '团队页定稿' },
          ],
        },
        {
          code: 'O3', short: '触达', title: '触达（须负责人授权）',
          krs: [
            { id: 'x3-1', code: 'KR3.1', title: '授权后有效对话达标', short: '有效对话' },
            { id: 'x3-2', code: 'KR3.2', title: '有效对话进入「可安排下一步」的比例达标', short: '可安排下一步比例' },
          ],
        },
        {
          code: 'O4', short: '经营关系', title: '经营关系',
          krs: [
            { id: 'x4-1', code: 'KR4.1', title: '活跃关系达标' },
            { id: 'x4-2', code: 'KR4.2', title: '深度分层可盘点' },
            { id: 'x4-3', code: 'KR4.3', title: '对象档案齐全，关键进展可出示', short: '对象档案齐全' },
          ],
        },
      ],
      items: [
        {
          id: 'x1', title: '扩充技术合伙人候选池', start: '09:06', end: '10:18', status: 'done', kr: 'x1-1',
          summary: '新增候选都记下来源；只是入池，不等于已接触。',
          result: '本轮入池完成',
        },
        {
          id: 'x2', title: '定记分卡分层规则', start: '10:18', end: '11:02', status: 'done', kr: 'x2-1',
          summary: '写清每一层的门槛，以及匹配理由和可核验证据的要求。',
          result: '规则定稿，可以试打',
        },
        {
          id: 'x3', title: '短名单记分试打', start: '11:05', end: null, status: 'doing', kr: 'x2-1',
          summary: '用新规则给短名单打一轮分，看谁该上调、谁该下调。',
          result: '进行中',
        },
      ],
      reviewLog: [
        { at: '09:10', from: null, to: 'green', basis: '9:06 开始扩充候选池，挂 O1' },
        { at: '12:10', from: 'green', to: 'green', basis: '复核：11:05 起在做记分试打' },
      ],
    },

    {
      id: 'morgan',
      name: 'Morgan',
      title: '融资',
      lamp: 'yellow',
      objectives: [
        {
          code: 'O1', short: '关 A 轮', title: '关成 A 轮',
          krs: [
            { id: 'g1-1', code: 'KR1', title: '融资叙事（第一优先）', short: '融资叙事' },
            { id: 'g1-2', code: 'KR2', title: '技术指标（与 Leo 联动）', short: '技术证据' },
            { id: 'g1-3', code: 'KR3', title: '开源与开发者生态（与 Kai 联动）', short: '开源证据' },
            { id: 'g1-4', code: 'KR4', title: '产品市场反馈（与 Avery、Riley 联动）', short: '产品反馈证据' },
            { id: 'g1-5', code: 'KR5', title: '团队与人才（与 Alex 联动）', short: '团队证据' },
          ],
        },
        {
          code: 'O2', short: '投资人关系', title: '经营投资人关系',
          krs: [
            { id: 'g2-1', code: '发现 · 机构', title: '短名单 30 家，每家有匹配理由和授权状态', short: '短名单 30 家' },
            { id: 'g2-2', code: '发现 · 个人', title: '个人投资人和投资经理管线', short: '个人管线' },
            { id: 'g2-3', code: '匹配', title: '深度画像，筛出值得负责人见面的机构', short: '深度画像' },
            { id: 'g2-4', code: '触达', title: '有效对话（须授权）', short: '须授权' },
            { id: 'g2-5', code: '经营', title: '活跃联系人与尽调准备', short: '活跃联系人' },
          ],
        },
      ],
      items: [
        {
          id: 'g1', title: '完成融资叙事调研并完成第一份文档', start: '09:00', end: '09:27', status: 'done', kr: 'g1-1',
          summary: '调研融资叙事，写出第一份文档，事实和计划分开写。',
          result: '第一份文档完成',
        },
        {
          id: 'g2', title: '最小触达 5 家', start: '09:27', end: null, status: 'blocked', kr: 'g2-4',
          summary: '触达 5 家的范围和话术草稿已备好，未授权不外联。',
          result: '阻塞',
          blocker: { who: '负责人', condition: '负责人批准最小触达 5 家' },
        },
        {
          id: 'g3', title: '写短名单匹配理由', start: '09:44', end: null, status: 'doing', kr: 'g2-1',
          summary: '逐家写明为什么匹配，并标注授权状态。',
          result: '进行中',
        },
      ],
      reviewLog: [
        { at: '09:04', from: null, to: 'green', basis: '9:00 开始叙事调研，挂 O1 KR1' },
        { at: '09:29', from: 'green', to: 'yellow', basis: '触达须授权，等谁和继续条件已写清' },
        { at: '12:10', from: 'yellow', to: 'yellow', basis: '复核：授权未到；短名单匹配理由在做' },
      ],
    },

    {
      id: 'mia',
      name: 'Mia',
      title: '秘书',
      lamp: 'red',
      idleFrom: '09:03',
      objectives: [
        {
          code: 'O1', short: '两套主体', title: '搭两套主体',
          krs: [
            { id: 'y1-1', code: '', title: '中国纯内资公司 ＋ 海外全球公司' },
            { id: 'y1-2', code: '', title: '中国公司尽快注册' },
            { id: 'y1-3', code: '', title: '第一次正式融资前架构定死' },
          ],
        },
        {
          code: 'O2', short: '命名', title: '命名与名称手续',
          krs: [
            { id: 'y2-1', code: '', title: '推进六块命名候选' },
            { id: 'y2-2', code: '', title: '可用性核查（字号／商标／域名）' },
          ],
        },
        {
          code: 'O3', short: '上线维护', title: '经营与上线维护',
          krs: [
            { id: 'y3-1', code: '', title: '证照、备案、业务账号、上线检查' },
            { id: 'y3-2', code: '', title: '协调英文版产品先行' },
          ],
        },
        {
          code: 'O4', short: '合规备案', title: '合规与备案',
          krs: [
            { id: 'y4-1', code: '', title: '只研究、列清单、备材料，不擅自提交' },
            { id: 'y4-2', code: '', title: '按必须先办／上线时／运营中更新' },
          ],
        },
        {
          code: 'OK2', short: '琐碎办理', title: '琐碎办理',
          krs: [
            { id: 'y5-1', code: '', title: '琐碎事项直接办' },
            { id: 'y5-2', code: '', title: '需出面或授权时找负责人' },
          ],
        },
      ],
      items: [
        {
          id: 'y1', title: '确认今日办理清单', start: '09:00', end: '09:03', status: 'done', kr: 'y5-1',
          summary: '列出今天要办的琐碎事项。',
          result: '清单已确认',
        },
      ],
      reviewLog: [
        { at: '09:02', from: null, to: 'green', basis: '9:00 开始确认办理清单，挂 OK2' },
        { at: '10:05', from: 'green', to: 'red', basis: '9:03 后没有新工作项，也没有报告阻塞' },
        { at: '12:10', from: 'red', to: 'red', basis: '复核：仍没有新工作项，也没有报告阻塞' },
      ],
    },
  ],
};

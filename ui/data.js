// 全部为示意数据。各页共用；页面上的汇总和信号读数都由这里计算得出。
//
// 类与信号是多对多：一个类可以挂多个信号，一个信号也可以横跨多个类（见 social-cac）。
// 指标聚合方式 agg：sum 求和；weighted 按 weight 字段加权（如 获客成本 = 总花费 / 总有效注册）；
// ok 统计 kind 为 ok 的实例数。
const REGS = { key: "regs", label: "有效注册", agg: "sum" };
const CAC = { key: "cost", label: "获客成本", agg: "weighted", weight: "regs", prefix: "¥" };

window.DATA = {
  classes: [
    {
      id: "xhs-growth", name: "小红书增长业务", noun: "账号", owner: "增长总管",
      desc: "小红书渠道的账号矩阵，负责发帖和获客。",
      windowNote: "有效注册、获客成本：滚动 7 天",
      talkHint: "把所有受限账号的发帖先停掉",
      metrics: [{ key: "posts", label: "已发布帖子", agg: "sum" }, REGS, CAC],
      instances: [
        { id: "01", name: "账号 01", state: "正常",   kind: "ok",   posts: 12, regs: 18, cost: 24, task: null, owner: "内容岗", updated: "11-06 09:20" },
        { id: "02", name: "账号 02", state: "正常",   kind: "ok",   posts: 8,  regs: 11, cost: 31, task: "fix", owner: "获客 Agent", updated: "11-06 10:05" },
        { id: "03", name: "账号 03", state: "受限",   kind: "bad",  posts: 3,  regs: 2,  cost: 96, task: "recover", owner: "账号运营岗", updated: "11-06 08:40" },
        { id: "04", name: "账号 04", state: "正常",   kind: "ok",   posts: 5,  regs: 9,  cost: 42, task: "fix", owner: "获客 Agent", updated: "11-05 18:30" },
        { id: "05", name: "账号 05", state: "注册中", kind: "idle", posts: 0,  regs: 0,  cost: null, task: "register", owner: "账号运营岗", updated: "11-06 09:55" },
        { id: "06", name: "账号 06", state: "正常",   kind: "ok",   posts: 6,  regs: 6,  cost: 68, task: "fix", owner: "投放岗", updated: "11-06 10:12" },
        { id: "07", name: "账号 07", state: "待验证", kind: "idle", posts: 0,  regs: 0,  cost: null, task: "verify", owner: "账号运营岗", updated: "11-05 16:10" },
      ],
    },
    {
      id: "douyin-growth", name: "抖音增长业务", noun: "账号", owner: "增长总管",
      desc: "抖音渠道的短视频账号，负责视频产出和获客。",
      windowNote: "有效注册、获客成本：滚动 7 天",
      talkHint: "把账号 05 的投放预算减半",
      metrics: [{ key: "videos", label: "已发布视频", agg: "sum" }, REGS, CAC],
      instances: [
        { id: "01", name: "账号 01", state: "正常",   kind: "ok",   videos: 20, regs: 42, cost: 19, task: null, owner: "内容 Agent", updated: "11-06 09:02" },
        { id: "02", name: "账号 02", state: "正常",   kind: "ok",   videos: 14, regs: 27, cost: 23, task: "dy-schedule", owner: "内容岗", updated: "11-05 19:20" },
        { id: "03", name: "账号 03", state: "正常",   kind: "ok",   videos: 9,  regs: 16, cost: 28, task: "dy-script", owner: "内容 Agent", updated: "11-06 08:15" },
        { id: "04", name: "账号 04", state: "注册中", kind: "idle", videos: 0,  regs: 0,  cost: null, task: "dy-register", owner: "账号运营岗", updated: "11-05 17:45" },
        { id: "05", name: "账号 05", state: "正常",   kind: "ok",   videos: 6,  regs: 5,  cost: 40, task: "dy-schedule", owner: "内容岗", updated: "11-06 10:30" },
      ],
    },
    {
      id: "store-ops", name: "线下门店运营", noun: "门店", owner: "门店运营总管",
      desc: "直营门店的营业状态、订单和客单价。",
      windowNote: "订单量、客单价：滚动 7 天",
      talkHint: "列出本周需要复检的门店",
      metrics: [
        { key: "orders", label: "订单量", agg: "sum" },
        { key: "ticket", label: "客单价", agg: "weighted", weight: "orders", prefix: "¥" },
      ],
      instances: [
        { id: "jingan",  name: "静安店", state: "营业中",   kind: "ok",   orders: 1240, ticket: 86, task: null, owner: "门店运营岗", updated: "11-06 09:00" },
        { id: "xuhui",   name: "徐汇店", state: "营业中",   kind: "ok",   orders: 980,  ticket: 92, task: null, owner: "巡店 Agent", updated: "11-06 09:00" },
        { id: "tianhe",  name: "天河店", state: "停业整改", kind: "bad",  orders: 120,  ticket: 71, task: "st-rectify", owner: "门店运营总管", updated: "11-06 10:20" },
        { id: "nanshan", name: "南山店", state: "筹备中",   kind: "idle", orders: 0,    ticket: null, task: "st-open", owner: "门店拓展岗", updated: "11-04 15:30" },
        { id: "xihu",    name: "西湖店", state: "营业中",   kind: "ok",   orders: 860,  ticket: 78, task: null, owner: "门店运营岗", updated: "11-05 21:10" },
      ],
    },
    {
      id: "support", name: "客服工单", noun: "队列", owner: "客服总管",
      desc: "按业务划分的客服队列，看响应时效和满意度。",
      windowNote: "工单量、首响时长、满意度：滚动 7 天",
      talkHint: "把售后队列的超时工单分流到售前",
      metrics: [
        { key: "tickets", label: "工单量", agg: "sum" },
        { key: "firstResp", label: "首响时长", agg: "weighted", weight: "tickets", suffix: " 分钟" },
        { key: "csat", label: "满意度", agg: "weighted", weight: "tickets", suffix: "%" },
      ],
      instances: [
        { id: "presale",  name: "售前队列", state: "正常", kind: "ok",  tickets: 420, firstResp: 3,  csat: 96, task: null, owner: "售前客服 Agent", updated: "11-06 10:40" },
        { id: "aftersale", name: "售后队列", state: "积压", kind: "bad", tickets: 610, firstResp: 14, csat: 81, task: "sp-backlog", owner: "客服总管", updated: "11-06 10:45" },
        { id: "billing",  name: "账单队列", state: "正常", kind: "ok",  tickets: 150, firstResp: 5,  csat: 92, task: null, owner: "账单客服岗", updated: "11-06 09:30" },
        { id: "overseas", name: "海外队列", state: "正常", kind: "ok",  tickets: 90,  firstResp: 9,  csat: 90, task: null, owner: "海外客服岗", updated: "11-05 23:50" },
      ],
    },
    {
      id: "paid-ads", name: "付费投放", noun: "计划", owner: "投放总管",
      desc: "各渠道的付费投放计划，看花费和转化。",
      windowNote: "花费、转化、转化成本：滚动 7 天",
      talkHint: "暂停所有转化成本超过 ¥60 的计划",
      metrics: [
        { key: "spend", label: "花费", agg: "sum", prefix: "¥" },
        { key: "conv", label: "转化", agg: "sum" },
        { key: "cpa", label: "转化成本", agg: "weighted", weight: "conv", prefix: "¥" },
      ],
      instances: [
        { id: "p1", name: "计划 P1", state: "投放中", kind: "ok",   spend: 18000, conv: 600, cpa: 30, task: null, owner: "投放 Agent", updated: "11-06 10:00" },
        { id: "p2", name: "计划 P2", state: "投放中", kind: "ok",   spend: 9000,  conv: 200, cpa: 45, task: "ads-p2", owner: "投放岗", updated: "11-06 09:40" },
        { id: "p3", name: "计划 P3", state: "已暂停", kind: "idle", spend: 0,     conv: 0,   cpa: null, task: null, owner: "投放岗", updated: "11-03 11:00" },
        { id: "p4", name: "计划 P4", state: "学习期", kind: "idle", spend: 2000,  conv: 20,  cpa: 100, task: null, owner: "投放 Agent", updated: "11-06 08:30" },
      ],
    },
    {
      id: "membership", name: "会员运营", noun: "分层", owner: "会员运营总管",
      desc: "按生命周期划分的会员分层，看规模和复购。",
      windowNote: "复购率：滚动 30 天",
      talkHint: "给沉默会员发一轮召回券",
      metrics: [
        { key: "members", label: "会员数", agg: "sum" },
        { key: "repurchase", label: "复购率", agg: "weighted", weight: "members", suffix: "%" },
      ],
      instances: [
        { id: "new",    name: "新客",   state: "正常",     kind: "ok",  members: 5200, repurchase: 12, task: null, owner: "触达 Agent", updated: "11-06 07:00" },
        { id: "active", name: "活跃",   state: "正常",     kind: "ok",  members: 3100, repurchase: 38, task: null, owner: "会员运营岗", updated: "11-05 20:00" },
        { id: "silent", name: "沉默",   state: "流失风险", kind: "bad", members: 6400, repurchase: 3,  task: "mb-winback", owner: "会员运营岗", updated: "11-06 09:10" },
        { id: "vip",    name: "高价值", state: "正常",     kind: "ok",  members: 800,  repurchase: 61, task: null, owner: "会员运营岗", updated: "11-04 14:20" },
      ],
    },
  ],

  // state 是默认状态：normal 表示所有指标都达到预期，其余表示至少一个未达到。
  // metrics 里没写 label 的，定义取自所挂类的同名指标。
  signals: [
    { id: "xhs-cac", name: "小红书获客效率", classIds: ["xhs-growth"], owner: "增长总管", state: "low",
      level: "渠道 + 帖子", window: "滚动 7 天", talkHint: "为什么这周成本涨了？",
      metrics: [{ key: "regs", op: ">=", value: 70 }, { key: "cost", op: "<=", value: 25 }] },
    { id: "xhs-health", name: "小红书账号健康度", classIds: ["xhs-growth"], owner: "增长总管", state: "low",
      level: "账号", window: "实时", talkHint: "哪些账号最可能被限流？",
      metrics: [{ key: "ok", label: "可用账号", agg: "ok", op: ">=", value: 6 }] },
    { id: "xhs-content", name: "小红书内容产出", classIds: ["xhs-growth"], owner: "增长总管", state: "normal",
      level: "账号 + 帖子", window: "滚动 7 天", talkHint: "下周的发帖量够吗？",
      metrics: [{ key: "posts", op: ">=", value: 30 }] },
    { id: "social-cac", name: "社媒渠道总获客", classIds: ["xhs-growth", "douyin-growth"], owner: "增长总管", state: "normal",
      level: "跨渠道汇总", window: "滚动 7 天", talkHint: "预算应该往哪个渠道倾斜？",
      metrics: [{ key: "regs", op: ">=", value: 120 }, { key: "cost", op: "<=", value: 30 }] },
    { id: "douyin-cac", name: "抖音获客效率", classIds: ["douyin-growth"], owner: "增长总管", state: "normal",
      level: "渠道 + 视频", window: "滚动 7 天", talkHint: "哪个账号的成本最值得优化？",
      metrics: [{ key: "regs", op: ">=", value: 80 }, { key: "cost", op: "<=", value: 25 }] },
    { id: "douyin-output", name: "抖音内容产出", classIds: ["douyin-growth"], owner: "增长总管", state: "low",
      level: "账号 + 视频", window: "滚动 7 天", talkHint: "产出缺口主要在哪个账号？",
      metrics: [{ key: "videos", op: ">=", value: 60 }] },
    { id: "store-sales", name: "门店订单与客单价", classIds: ["store-ops"], owner: "门店运营总管", state: "normal",
      level: "门店", window: "滚动 7 天", talkHint: "哪家店的客单价在下滑？",
      metrics: [{ key: "orders", op: ">=", value: 3000 }, { key: "ticket", op: ">=", value: 80 }] },
    { id: "store-compliance", name: "门店合规营业", classIds: ["store-ops"], owner: "门店运营总管", state: "critical",
      level: "门店", window: "实时", talkHint: "天河店最快什么时候能复业？",
      metrics: [{ key: "ok", label: "营业中门店", agg: "ok", op: ">=", value: 5 }] },
    { id: "support-sla", name: "客服响应时效", classIds: ["support"], owner: "客服总管", state: "low",
      level: "队列", window: "滚动 7 天", talkHint: "售后积压什么时候能清完？",
      metrics: [{ key: "firstResp", op: "<=", value: 5 }] },
    { id: "support-csat", name: "客服满意度", classIds: ["support"], owner: "客服总管", state: "normal",
      level: "队列", window: "滚动 7 天", talkHint: "差评主要集中在什么问题？",
      metrics: [{ key: "csat", op: ">=", value: 85 }] },
    { id: "ads-cpa", name: "投放转化成本", classIds: ["paid-ads"], owner: "投放总管", state: "normal",
      level: "计划", window: "滚动 7 天", talkHint: "计划 P4 还要学习多久？",
      metrics: [{ key: "conv", op: ">=", value: 800 }, { key: "cpa", op: "<=", value: 40 }] },
    { id: "member-repurchase", name: "会员复购率", classIds: ["membership"], owner: "会员运营总管", state: "low",
      level: "分层", window: "滚动 30 天", talkHint: "沉默会员还值得继续召回吗？",
      metrics: [{ key: "repurchase", op: ">=", value: 20 }] },
  ],

  // classIds：任务属于哪些类。signalId：由哪个信号驱动，null 表示不由信号驱动、只出现在类页。
  tasks: [
    {
      id: "fix", name: "修正获客策略", role: "增长总管", classIds: ["xhs-growth"], signalId: "xhs-cac",
      objects: 15, objectsNote: "3 账号 + 12 帖子",
      review: "11-10", before: "46 / ¥38", after: "待复盘", status: "进行中",
      children: [
        { id: "fix-1", name: "定位低效帖子", role: "数据岗", objects: 12, objectsNote: "12 帖子",
          review: "11-05", before: "9 / ¥96", after: "不改变读数", status: "已完成" },
        { id: "fix-2", name: "重写低效帖子标题", role: "内容岗", objects: 5, objectsNote: "5 帖子",
          review: "11-09", before: "3 / ¥112", after: "待复盘", status: "进行中" },
        { id: "fix-3", name: "暂停账号 06 高成本投放", role: "投放岗", objects: 1, objectsNote: "1 账号",
          review: "11-08", before: "6 / ¥68", after: "待复盘", status: "进行中" },
      ],
    },
    {
      id: "recover", name: "恢复账号 03", role: "账号运营岗", classIds: ["xhs-growth"], signalId: "xhs-cac",
      objects: 1, objectsNote: "1 账号", link: "overview.html?id=xhs-growth#a-03",
      review: "11-08", before: "2 / ¥96", after: "待复盘", status: "进行中",
      children: [
        { id: "recover-1", name: "提交限流申诉", role: "账号运营岗", objects: 1, objectsNote: "1 账号",
          review: "11-07", before: "2 / ¥96", after: "待复盘", status: "进行中" },
      ],
    },
    {
      id: "cover-ab", name: "帖子封面 A/B 测试", role: "内容岗", classIds: ["xhs-growth"], signalId: "xhs-cac",
      objects: 6, objectsNote: "6 帖子",
      review: "11-03", before: "58 / ¥33", after: "52 / ¥35", status: "已完成", children: [],
    },
    {
      id: "register", name: "完成账号 05 注册", role: "账号运营岗", classIds: ["xhs-growth"], signalId: null,
      objects: 1, objectsNote: "1 账号", review: "11-07", status: "进行中", children: [],
    },
    {
      id: "verify", name: "完成账号 07 验证", role: "账号运营岗", classIds: ["xhs-growth"], signalId: null,
      objects: 1, objectsNote: "1 账号", review: "11-09", status: "进行中", children: [],
    },
    {
      id: "xhs-selfcheck", name: "账号封禁风险自查", role: "账号运营岗", classIds: ["xhs-growth"], signalId: "xhs-health",
      objects: 7, objectsNote: "7 账号",
      review: "11-04", before: "3", after: "4", status: "已完成", children: [],
    },
    {
      id: "dy-script", name: "复用高转化脚本", role: "内容岗", classIds: ["douyin-growth"], signalId: "douyin-cac",
      objects: 1, objectsNote: "1 账号",
      review: "11-11", before: "16 / ¥28", after: "待复盘", status: "进行中", children: [],
    },
    {
      id: "dy-schedule", name: "补足视频排期", role: "内容岗", classIds: ["douyin-growth"], signalId: "douyin-output",
      objects: 2, objectsNote: "2 账号",
      review: "11-12", before: "20", after: "待复盘", status: "进行中",
      children: [
        { id: "dy-schedule-1", name: "确认下周选题", role: "内容岗", objects: 2, objectsNote: "2 账号",
          review: "11-08", before: "20", after: "待复盘", status: "进行中" },
      ],
    },
    {
      id: "dy-register", name: "完成账号 04 注册", role: "账号运营岗", classIds: ["douyin-growth"], signalId: null,
      objects: 1, objectsNote: "1 账号", review: "11-08", status: "进行中", children: [],
    },
    {
      id: "st-rectify", name: "天河店停业整改", role: "门店运营总管", classIds: ["store-ops"], signalId: "store-compliance",
      objects: 1, objectsNote: "1 门店", link: "overview.html?id=store-ops#a-tianhe",
      review: "11-13", before: "3", after: "待复盘", status: "进行中",
      children: [
        { id: "st-rectify-1", name: "消防复检", role: "门店安全岗", objects: 1, objectsNote: "1 门店",
          review: "11-10", before: "3", after: "待复盘", status: "进行中" },
        { id: "st-rectify-2", name: "补办卫生许可", role: "证照岗", objects: 1, objectsNote: "1 门店",
          review: "11-12", before: "3", after: "待复盘", status: "进行中" },
      ],
    },
    {
      id: "st-open", name: "南山店开业筹备", role: "门店拓展岗", classIds: ["store-ops"], signalId: null,
      objects: 1, objectsNote: "1 门店", review: "11-20", status: "进行中", children: [],
    },
    {
      id: "sp-backlog", name: "清理售后积压", role: "客服总管", classIds: ["support"], signalId: "support-sla",
      objects: 1, objectsNote: "1 队列", link: "overview.html?id=support#a-aftersale",
      review: "11-09", before: "14 分钟", after: "待复盘", status: "进行中",
      children: [
        { id: "sp-backlog-1", name: "临时加派坐席", role: "排班岗", objects: 1, objectsNote: "1 队列",
          review: "11-07", before: "14 分钟", after: "待复盘", status: "进行中" },
        { id: "sp-backlog-2", name: "常见问题自动分流", role: "知识库岗", objects: 1, objectsNote: "1 队列",
          review: "11-09", before: "14 分钟", after: "待复盘", status: "进行中" },
      ],
    },
    {
      id: "ads-p2", name: "压缩计划 P2 出价", role: "投放岗", classIds: ["paid-ads"], signalId: "ads-cpa",
      objects: 1, objectsNote: "1 计划",
      review: "11-10", before: "200 / ¥45", after: "待复盘", status: "进行中", children: [],
    },
    {
      id: "mb-winback", name: "沉默会员召回", role: "会员运营岗", classIds: ["membership"], signalId: "member-repurchase",
      objects: 6400, objectsNote: "6400 会员",
      review: "11-15", before: "3%", after: "待复盘", status: "进行中", children: [],
    },
  ],

  // 三档状态对所有信号通用，{owner} 替换成信号的负责总管。
  signalStates: [
    { key: "critical", label: "重大异常，影响全局目标", kind: "bad", mode: "升级裁决模式",
      text: "{owner}暂停相关任务并上报；由负责人决定是否调整全局目标或预算。" },
    { key: "low", label: "持续低于预期", kind: "warn", mode: "策略审查模式",
      text: "{owner}收到异常，分析原因并提出修正策略；负责人可以订阅分析结果，但不直接接管基层任务。" },
    { key: "normal", label: "正常范围", kind: "ok", mode: "常规运行",
      text: "任务由各岗自行推进；负责人只看周期汇总，不需要介入。" },
  ],
};

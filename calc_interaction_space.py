#!/usr/bin/env python3
"""可声明交互：类型空间枚举。词汇与合法性规则以本文件为准。"""

HOSTS = ["text-card", "doc-block", "series-card", "card-slot", "tree", "series"]

# 零件结构上能作用的对象（不含 view，view 单独计）
HOST_TARGETS = {
    "text-card":   ["part", "field", "selection"],
    "doc-block":   ["part", "block", "field", "item", "selection"],
    "series-card": ["part", "field", "selection"],
    "card-slot":   ["part", "field"],          # 字段是绑定，不是自由正文；无选区涂色
    "tree":        ["part", "item", "field"],
    "series":      ["part", "field"],
}

VERBS = ["edit", "append", "remove", "reorder", "apply", "set", "call-mcp", "dispatch"]

# (target, verb) 是否有意义（与宿主无关的语义合法性）
# edit：改值。选区上的「打字」仍算 field/item 的 edit，不算 selection.edit
# append：给容器加子项。field/selection 不是容器。
# remove：删对象。view 不在此表。删选区文字归入 edit。
# reorder：同级重排。
# apply：给内容加标记（颜色/加粗等），参数是 mark+value。
# set：改结构化属性（theme、显隐、列数）。
# call-mcp / dispatch：对某个对象发起外部动作。
VALID_TARGET_VERB = {
    ("part", "append"): True,      # 加兄弟零件（或视为向 view 追加，挂在 part 上的动作）
    ("part", "remove"): True,
    ("part", "reorder"): True,
    ("part", "apply"): True,       # 如整卡强调色
    ("part", "set"): True,
    ("part", "call-mcp"): True,
    ("part", "dispatch"): True,
    ("block", "append"): True,     # 加相邻块（段/标题/列表）
    ("block", "remove"): True,
    ("block", "reorder"): True,
    ("block", "apply"): True,
    ("block", "set"): True,
    ("block", "call-mcp"): True,
    ("block", "dispatch"): True,
    ("field", "edit"): True,
    ("field", "apply"): True,      # 整段着色
    ("field", "set"): True,
    ("field", "call-mcp"): True,
    ("field", "dispatch"): True,
    ("item", "edit"): True,
    ("item", "append"): True,
    ("item", "remove"): True,
    ("item", "reorder"): True,
    ("item", "apply"): True,
    ("item", "set"): True,
    ("item", "call-mcp"): True,
    ("item", "dispatch"): True,
    ("selection", "apply"): True,  # 主场景：选中文字后上标记
    ("selection", "call-mcp"): True,
    ("selection", "dispatch"): True,
}

VIEW_VERBS = ["append", "reorder", "apply", "set", "call-mcp", "dispatch"]  # 加零件、重排、整页主题、外部动作

# 参数（不算类型，只算实例）
PLACEMENTS = ["hover", "always", "toolbar", "sticky", "on-select"]
MARKS = ["color", "background", "bold", "italic", "underline", "strike", "link", "size"]
COLORS_24BIT = 16_777_216
COMMIT = ["blur", "enter", "live"]  # edit 的参数


def part_triples():
    out = []
    for host in HOSTS:
        for target in HOST_TARGETS[host]:
            for verb in VERBS:
                if VALID_TARGET_VERB.get((target, verb)):
                    out.append((host, target, verb))
    return out


def view_types():
    return [("view", "view", v) for v in VIEW_VERBS]


def classify(triple, phase="scheme"):
    """返回 implemented | scheme | reserved | out

    implemented: 第一期已落地
    scheme: 本方案原语能表达且计划纳入运行时（含分波实现）
    reserved: 类型空间里有，本方案槽位预留（乙/丙）但不承诺本波运行时
    """
    host, target, verb = triple
    # 第一期已落地（仅 text-card / doc-block，且动词有限）
    p1 = {
        ("text-card", "field", "edit"),
        ("text-card", "part", "remove"),
        ("doc-block", "field", "edit"),
        ("doc-block", "item", "edit"),
        ("doc-block", "item", "append"),
        ("doc-block", "item", "remove"),
        ("doc-block", "block", "remove"),
    }
    if (host, target, verb) in p1:
        return "implemented"
    if verb in ("call-mcp", "dispatch"):
        return "reserved"
    # 本方案：选区 + 带参动作，覆盖本地 mutate：edit/append/remove/reorder/apply/set
    if verb in ("edit", "append", "remove", "reorder", "apply", "set"):
        return "scheme"
    return "out"


def main():
    parts = part_triples()
    views = view_types()
    all_types = views + parts
    raw = len(HOSTS) * 6 * len(VERBS) + len(VERBS)  # 6 含 view? 不这么算
    raw_naive = len(HOSTS) * len(["view","part","block","field","item","selection"]) * len(VERBS) + len(VERBS)

    buckets = {"implemented": [], "scheme": [], "reserved": [], "out": []}
    for t in all_types:
        buckets[classify(t)].append(t)

    n = len(all_types)
    n_impl = len(buckets["implemented"])
    n_scheme_runtime = len(buckets["implemented"]) + len(buckets["scheme"])  # 方案能表达并纳入本地运行时
    n_scheme_express = n_scheme_runtime + len(buckets["reserved"])  # 加乙丙槽位
    assert n == sum(len(v) for v in buckets.values())

    # 错误展开：把标记/颜色/位置当成独立功能
    n_wrong_marks = n * len(MARKS)  # 每个类型再乘 8 种标记（很多类型根本不是 apply）
    n_wrong_color = n_scheme_runtime * COLORS_24BIT  # 更离谱
    # 更贴用户直觉的「一个个做」展开：仅 apply×selection 上，8 标记 × 位置 × 颜色
    apply_sel = [t for t in all_types if t[1] == "selection" and t[2] == "apply"]
    n_color_features = len(apply_sel) * len(MARKS) * len(PLACEMENTS) * COLORS_24BIT

    print("NAIVE_RAW_HOST_TARGET_VERB", len(HOSTS) * 6 * len(VERBS))
    print("VIEW_TYPES", len(views))
    print("PART_TYPES", len(parts))
    print("TYPED_SPACE", n)
    print("P1_IMPLEMENTED", n_impl)
    print("SCHEME_LOCAL", n_scheme_runtime, f"{n_scheme_runtime/n:.4f}")
    print("SCHEME_PLUS_RESERVED", n_scheme_express, f"{n_scheme_express/n:.4f}")
    print("RESERVED", len(buckets["reserved"]))
    print("P1_RATIO", f"{n_impl/n:.4f}")
    print("APPLY_SELECTION_TYPES", len(apply_sel))
    print("WRONG_EXPAND_COLOR_FEATURES", n_color_features)
    print("INSTANCE_SPACE", "infinite")
    print("---VIEW---")
    for t in views:
        print(classify(t), *t)
    print("---PART---")
    for t in parts:
        print(classify(t), *t)

    # 原语个数
    primitives = [
        "field-edit",
        "structural-append-remove",
        "reorder",
        "parameterized-action",
        "text-selection",
        "apply-mark",
        "declared-placement",
        "set-property",
        "call-mcp",
        "dispatch-harness",
    ]
    print("PRIMITIVES", len(primitives))


if __name__ == "__main__":
    main()

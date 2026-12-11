"""Render a value comparison from observed inputs and user-selected scales."""

import re

from engine import compare_rows
from research_value import link, plain


def literal(value):
    quoted = repr(value)
    fence_character = chr(96)
    runs = re.findall(f"{fence_character}+", quoted)
    fence = fence_character * (max(map(len, runs), default=0) + 1)
    return fence + quoted.replace("|", r"\|") + fence


def whitespace_counts(value):
    return (value.count("\t"), value.count("\n"), value.count("\r"), len(value) - len(value.rstrip(" ")))


def whitespace_note(values, names):
    left, right = map(whitespace_counts, values)
    labels = ("制表符", "换行", "回车", "末尾空格")
    changes = [index for index, (a, b) in enumerate(zip(left, right)) if a != b]
    if not changes:
        return ""
    clauses = []
    for name, counts in zip(names, (left, right)):
        details = "、".join(f"{counts[index]} 个{labels[index]}" for index in changes)
        clauses.append(f"{name} 的输出含 {details}")
    return "。".join(clauses) + "。"


def scale_rows(row, inputs):
    fields = {}
    if inputs["avoid"]:
        fields["禁用字符数"] = row["avoid"]
    if inputs["shorter"]:
        fields["输出字符数"] = row["length"]
    if not fields:
        return None
    rows = {
        side: {field: {"state": "supported", "value": values[index]} for field, values in fields.items()}
        for index, side in enumerate(("left", "right"))
    }
    return compare_rows(rows, [{"field": field, "direction": "min"} for field in fields])


def source_link(source, py_version):
    if not source["module"]:
        return f"本地源码第 {source['line']} 行"
    filename = source["source_ref"]
    ref = f"https://github.com/python/cpython/blob/v{py_version}/Lib/{filename}#L{source['line']}"
    return link(source["label"] + " 定义", ref)


def render(result):
    rules = result["conditions"]
    witnesses = result["witnesses"]
    names = [plain(obj["label"]) for obj in result["sources"]]
    main_witness = (witnesses.get("left_clear") or witnesses.get("right_clear")
                    or witnesses.get("left_short") or witnesses.get("right_short") or witnesses.get("difference"))
    lines = [f"# 代码价值比较｜{plain(rules['purpose'])}", "", "## 发现了什么", ""]
    if main_witness:
        lines.append(f"同样输入 **{literal(main_witness['input'])}**，"
                     f"**{names[0]}** 输出 **{literal(main_witness['outputs'][0])}**，"
                     f"**{names[1]}** 输出 **{literal(main_witness['outputs'][1])}**。")
        spacing = whitespace_note(main_witness["outputs"], names)
        if spacing:
            lines.append(spacing)
        if rules["avoid"] and (main_witness["avoid"][0] == 0 < main_witness["avoid"][1]
                               or main_witness["avoid"][1] == 0 < main_witness["avoid"][0]):
            clear = main_witness["avoid"].index(0)
            lines.append(f"这次只有 **{names[clear]}** 的输出完全避开了你指定的字符 {literal(rules['avoid'])}。"
                         "若这些字符在目标位置不能出现，这个输入足以影响采用决定。")
        elif rules["shorter"] and main_witness["length"][0] != main_witness["length"][1]:
            winner = main_witness["length"].index(min(main_witness["length"]))
            size = abs(main_witness["length"][0] - main_witness["length"][1])
            lines.append(f"在你关心输出长度的情况下，**{names[winner]}** 对这个输入少输出 {size} 个字符。")
        else:
            lines.append("如果下游按具体文本处理结果，替换实现前应拿这个输入检查下游是否仍接受输出。")
    else:
        lines.append("在本次输入范围和搜索预算内，没有找到输出不同的例子。"
                     "这一结果支持继续试用，但不足以证明所有输入下都能互换。")

    if main_witness or "agreement" in witnesses:
        lines += ["", "## 有多好？", ""]
        if "agreement" in witnesses:
            row = witnesses["agreement"]
            lines.append(f"也找到了结果一致的输入 {literal(row['input'])}，两边都输出 {literal(row['outputs'][0])}。")
        for key, name, other in (("left_clear", names[0], names[1]), ("right_clear", names[1], names[0])):
            if key in witnesses:
                row = witnesses[key]
                lines.append(f"- 输入 {literal(row['input'])} 时，**{name}** 完全避开指定字符，"
                             f"**{other}** 的输出含有 {max(row['avoid'])} 个。")
        if {"left_clear", "right_clear"} <= witnesses.keys():
            lines.append("两边各有一个更适合的输入。实际选择取决于你最常见的输入包含哪些字符。")
        for key, index in (("left_short", 0), ("right_short", 1)):
            if key in witnesses:
                row = witnesses[key]
                delta = row["length"][1 - index] - row["length"][index]
                lines.append(f"- 输入 {literal(row['input'])} 时，两边都符合字符要求。"
                             f"**{names[index]}** 的输出短 {delta} 个字符。")
        if rules["shorter"] and main_witness:
            sizes = main_witness["length"]
            lines.append(f"开头例子输出分别长 {sizes[0]} 和 {sizes[1]} 个字符。"
                         "若短的一边仍含不允许的字符，短输出无法满足这一用途。"
                         "这里衡量的是输出长度，运行成本仍未知。")

    if main_witness:
        lines += ["", "## 好在哪？", "",
                  "把同一个输入送给两边，可以直接看出调用者会拿到什么。",
                  "", "| 输入 | " + names[0] + " | " + names[1] + " |", "| --- | --- | --- |"]
        distinct = {row["input"]: row for row in witnesses.values()}
        for row in distinct.values():
            lines.append("| " + " | ".join([literal(row["input"]), *(literal(value) for value in row["outputs"])]) + " |")
        lines += ["", "## 好的价值可以复用吗？", ""]
        if rules["avoid"] and ("left_clear" in witnesses or "right_clear" in witnesses):
            lines.append("可把表中含指定字符的例子接到使用结果的那一步，检查是否被当作分隔符、被拒绝或要求额外转换。"
                         "有哪一类输入就先核对哪一行，再决定是否复用生成相应输出的实现。")
        else:
            lines.append("把开头的输入放进你要迁移的实际调用，先比较下游是否接受两种输出。"
                         "如果调用方只依赖两边都满足的行为，这个例子可以作为替换回归。")
        if rules["avoid"]:
            lines += ["", "## 还有哪些潜在价值？", "",
                      "保留表里的差异作回归，再测真实输入中这些字符连着出现、出现在开头或结尾时，"
                      "哪一种处理仍满足要求。"]
    if result["cases"]:
        case = result["cases"][0]
        lines += ["", f"**既有案例提示。** {plain(case['title'])} 的既有研究用过这一检查：{plain(case['action'])} "
                  f"它提供后续视角，以上运行例子由本次比较产生。 {link(*case['links'][0])}"]

    py_version = result["tools"]["python"]
    lines += ["", "## 深入阅读", "",
              f"- 输入只用 {literal(rules['alphabet'])} 中的字符，长度 {rules['min_size']} 至 {rules['max_size']}。"
              f"程序试了 {result['distinct_inputs']} 个不同输入，每种现象的搜索预算为 {rules['examples']}。",
              "- 示例由 Hypothesis 搜索并缩小，之后重新调用两边确认结果。搜索未覆盖全部可能输入。",
              "- 用途、字符范围和评价取向来自调用者。Griffe 读取接口声明；实际函数调用产生表中的结果。"]
    if rules["avoid"] or rules["shorter"]:
        lines.append("- VU 按调用者选择的尺度逐个输入比较；完整尺度与行值在 JSON。各输入的结果不合并为通用评分。")
    for index, source in enumerate(result["sources"]):
        ref = source_link(source, py_version)
        lines.append(f"- {names[index]} 的实际签名为 {plain(source['signature'])}。 {ref}")
        if source["author"]:
            lines.append(f"  - 作者说明（原文节选） {plain(source['author'])}")
    lines += [f"- 本轮版本为 Python {py_version}、Griffe {result['tools']['griffe']} 和 Hypothesis {result['tools']['hypothesis']}。"]
    if result["notes"]:
        lines.extend("- " + plain(note) for note in result["notes"])
    return "\n".join(lines) + "\n"

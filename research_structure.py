"""Extract local syntax evidence for research, without executing the input."""

import hashlib
import re


GRAMMARS = {
    ".gd": ("gdscript", {"function_definition"}, {"call", "attribute_call"}),
    ".java": ("java", {"method_declaration"}, {"method_invocation"}),
    ".js": ("javascript", {"function_declaration", "method_definition"}, {"call_expression"}),
    ".ts": ("typescript", {"function_declaration", "method_definition"}, {"call_expression"}),
}
MAX_SOURCE = 512 * 1024
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z_0-9]*\Z")
WORD = re.compile(r"[A-Z]+(?=[A-Z][a-z]|\b)|[A-Z]?[a-z]+")
BRANCHES = {"if_statement", "match_statement", "switch_expression", "switch_statement"}
LOOPS = {"for_statement", "enhanced_for_statement", "for_in_statement", "while_statement", "do_statement"}


def walk(node, stop_at=()):
    pending = [node]
    while pending:
        current = pending.pop()
        if current.type not in stop_at or current == node:
            yield current
            pending.extend(reversed(current.named_children))


def identifier(node):
    value = node.text.decode("utf-8") if node is not None else ""
    return value if IDENTIFIER.fullmatch(value) else ""


def call_name(node):
    name = node.child_by_field_name("name") or node.child_by_field_name("function")
    if name is not None and name.type in {"member_expression", "field_access", "navigation_expression"}:
        name = name.child_by_field_name("property") or name.child_by_field_name("name") or name.named_children[-1]
    if name is None and node.named_children:
        name = node.named_children[0]
    return identifier(name)


def leads(symbol, calls, controls):
    words = set(WORD.findall(re.sub(r"_", " ", symbol)))
    for site in calls:
        words.update(WORD.findall(site["name"].replace("_", " ")))
    words = {word.lower() for word in words}
    kinds = {site["kind"] for site in controls}
    routes = []
    if kinds & LOOPS and words & {"build", "layout", "generate"} and words & {"shuffle", "clone", "retry"}:
        routes.append("程序生成 关卡生成 失败重试 连通性")
    if kinds & BRANCHES and words & {"action", "command", "submit", "dispatch"}:
        routes.append("合法动作 状态分支 顺序行动")
    if words & {"emit", "connect", "dispatch"}:
        routes.append("事件驱动 状态转换")
    if kinds & LOOPS and {"force", "tick"} <= words:
        routes.append("力导向图布局 图上节点固定 关系图位置")
    if kinds & BRANCHES and {"transition", "enter", "exit"} <= words:
        routes.append("手势状态 直接操作画布 状态转换")
    return routes


def inspect_source(path, symbol):
    grammar = GRAMMARS.get(path.suffix.lower())
    if grammar is None:
        raise ValueError("源码结构支持 .gd、.java、.js 和 .ts")
    if not IDENTIFIER.fullmatch(symbol):
        raise ValueError("请指定有效的函数或方法名")
    with path.open("rb") as file:
        data = file.read(MAX_SOURCE + 1)
    if len(data) > MAX_SOURCE:
        raise ValueError("源码结构入口只读取不超过 512 KiB 的单个文件")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError("源码文件须为 UTF-8") from error
    try:
        from tree_sitter_language_pack import get_parser
    except ImportError as error:
        raise ValueError("请安装可选解析依赖：python -m pip install --only-binary=:all: -r source-requirements.txt") from error
    language, declarations, call_kinds = grammar
    try:
        root = get_parser(language).parse(data).root_node
    except (ImportError, OSError, TypeError, ValueError) as error:
        raise ValueError("本机解析器加载失败，请核对可选依赖和平台") from error
    matches = [node for node in walk(root) if node.type in declarations
               and identifier(node.child_by_field_name("name")) == symbol]
    if len(matches) != 1:
        raise ValueError(f"需要唯一的 {symbol} 定义，找到 {len(matches)} 个")
    node = matches[0]
    if node.has_error:
        raise ValueError(f"{symbol} 定义内有无法解析的语法")
    calls, controls = [], []
    for item in walk(node, declarations):
        line = item.start_point.row + 1
        if item.type in call_kinds:
            name = call_name(item)
            if name:
                calls.append({"line": line, "name": name})
        elif item.type in BRANCHES | LOOPS:
            controls.append({"line": line, "kind": item.type})
    return {
        "file": path.name, "source_sha256": hashlib.sha256(data).hexdigest(),
        "language": language, "symbol": symbol, "first_line": node.start_point.row + 1,
        "last_line": node.end_point.row + 1, "calls": calls[:48], "controls": controls[:24],
        "sites_truncated": len(calls) > 48 or len(controls) > 24,
        "file_has_parse_errors": root.has_error, "queries": leads(symbol, calls, controls),
    }

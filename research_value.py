"""Static observations and a layered value report for VU's research command."""

import ast
from collections import Counter
from html import escape
import json
from pathlib import PurePosixPath
import re
from urllib.parse import quote, urlsplit

from research_materials import DOCUMENTS, REPO_NAME, https_parts


MEANINGS = {
    "input-types": ("读取输入的类型", "可以核对代码是按一个输入还是多个输入的类型选择后续做法"),
    "managed": ("用函数定义进入与退出", "这个函数标注为上下文管理器，调用方可用一个代码块控制它的使用范围"),
    "exit": ("资源退出入口候选", "类中定义了用于退出的协议方法；调用方是否实际使用它需要核对"),
    "finally": ("退出时执行的代码", "可检查退出时程序打算做什么；实际执行情况需要实跑"),
    "with": ("限定一次使用的范围", "进入和离开这个范围时会调用对象的对应方法；离开后资源是否释放取决于对象的定义"),
    "async-with": ("可等待的使用范围", "调用方可以等待对象的进入或退出方法完成"),
    "handler": ("异常处理分支", "可以检查失败时选择处理、传递还是转换异常"),
    "yield": ("分次交付", "可检查产生第一份结果与继续产生结果之间保留了什么状态"),
}
IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9_$-]{2,}")
SAFE_REPO = re.compile(r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)")
DOI = re.compile(r"https://doi\.org/(10\.\d{4,9}/[^\s)>\]}\x22]+)")
NEXT_CHECKS = {
    "input-types": "保持第一个参数不变，只换第二个参数的类型，再比较是否选择另一种处理方式",
    "managed": "可令块内任务失败一次，看退出时应做的事是否仍执行，并核对调用方收到哪个错误",
    "exit": "用一个会失败的块和一个正常块调用同一对象，观察两次退出是否执行同样的处理",
    "finally": "分别让主体正常返回和抛出错误，检查退出代码是否运行、原错误是否仍传给调用方",
    "with": "比较块正常结束和块内抛出错误后的结果，查看对象在两种情况下是否都完成预期退出处理",
    "async-with": "安排一次正常退出和一次取消任务，观察待完成的退出操作是否被等待",
    "handler": "让这里的操作分别产生两种异常，观察哪些错误被处理、哪些仍由调用方接到",
    "yield": "让调用方只取第一项就停止，再取完全部结果，比较两种用法完成了哪些工作",
}


def dotted(expression):
    names = []
    while isinstance(expression, ast.Attribute) and len(names) < 5:
        names.append(expression.attr)
        expression = expression.value
    return ".".join(reversed([*names, expression.id])) if isinstance(expression, ast.Name) else ""


def visible_actions(body):
    actions = []
    for statement in body:
        if isinstance(statement, ast.Raise):
            raised = statement.exc.func if isinstance(statement.exc, ast.Call) else statement.exc
            actions.append("重新抛出当前错误" if statement.exc is None else
                           f"抛出 {dotted(raised)}" if dotted(raised) else "抛出错误")
        elif isinstance(statement, (ast.Expr, ast.Return, ast.Assign, ast.AnnAssign)):
            value = statement.value
            if isinstance(value, ast.Call) and (name := dotted(value.func)):
                actions.append(f"返回 {name} 的结果" if isinstance(statement, ast.Return) else f"调用 {name}")
            elif isinstance(statement, ast.Return):
                actions.append("从函数返回")
        if len(actions) == 2:
            break
    return actions


def observed_action(site):
    clauses = []
    if catches := site.get("catches"):
        clauses.append(f"声明捕获 {plain(catches)}")
    if subject := site.get("subject"):
        clauses.append(f"使用 {plain(subject)}")
    if actions := site.get("actions"):
        clauses.append("这里写有" + "与".join(plain(action) for action in actions))
    return "，".join(clauses) + "。" if clauses else ""


def readme_excerpt(text, name):
    if not PurePosixPath(name).name.casefold().startswith("readme"):
        return None
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        line = line.strip()
        if line.startswith(("```", "~~~")):
            mark = line[:3]
            fence = None if fence == mark else mark
            continue
        if fence or not line or line.startswith(("#", "<", "!", "[", "`", ">", "|", "---", "===")):
            continue
        line = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
        line = re.sub(r"^[-*]\s+", "", line).replace("`", "")
        if re.match(r"(?i)^(pip |npm |uv |install|license|copyright|contribut)", line):
            continue
        if len(line) >= 18 and (len(IDENTIFIER.findall(line)) >= 3 or re.search(r"[\u3400-\u9fff]{8,}", line)):
            excerpt = " ".join(line.split()[:19])[:136].rstrip()
            return {"line": number, "text": excerpt + ("…" if len(excerpt) < len(line) else "")}
    return None


def documented_examples(text):
    examples = {}
    lines = text.splitlines()
    for index, line in enumerate(lines[:-1]):
        prompt = line.strip()
        if not prompt.startswith(">>> ") or len(prompt) > 100:
            continue
        try:
            call = ast.parse(prompt[4:], mode="eval").body
            output = lines[index + 1].strip()
            if not isinstance(call, ast.Call) or not output or len(output) > 80:
                continue
            answer = ast.parse(output, mode="eval").body
            if not isinstance(answer, ast.Constant):
                continue
        except (SyntaxError, RecursionError, ValueError):
            continue
        if name := dotted(call.func):
            examples.setdefault(name, []).append({"line": index + 1, "input": prompt[4:], "output": output})
    for rows in examples.values():
        for row in rows[1:]:
            if row["input"] != rows[0]["input"] and row["output"] != rows[0]["output"]:
                return [rows[0], row]
    return []


FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*([A-Za-z0-9_-]*)")
RESULT_LABELS = {
    "distance": "距离结果", "get_matching_blocks": "哪些段落仍能对上",
    "get_opcodes": "哪里保持原样、替换或插入",
}


def fenced_lines(text):
    marker, language = "", ""
    for number, line in enumerate(text.splitlines(), 1):
        match = FENCE.match(line)
        if match and (not marker or match[1][0] == marker[0]):
            marker, language = ("", "") if marker else (match[1], match[2].casefold())
            continue
        yield number, line, language if marker else None


def fenced_examples(text):
    block = []
    blocks = []
    for number, line, language in fenced_lines(text):
        if language in {"python", "py"}:
            if block and number != block[-1][0] + 1:
                blocks.append(block)
                block = []
            block.append((number, line))
    if block:
        blocks.append(block)
    for block in blocks:
        if len(block) > 100:
            continue
        source = "\n".join(line for _, line in block)
        try:
            tree = ast.parse(source)
        except (SyntaxError, RecursionError, ValueError):
            continue
        literals, inputs, results = {}, [], []
        receiver = None
        for statement in tree.body:
            index = statement.lineno - 1
            line, content = block[index]
            if isinstance(statement, ast.Assign) and len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name):
                if isinstance(statement.value, (ast.Constant, ast.List, ast.Tuple, ast.Dict)) and len(content) <= 90:
                    literals[statement.targets[0].id] = ast.get_source_segment(source, statement.value)
                elif isinstance(statement.value, ast.Call):
                    parameters = [*statement.value.args, *(item.value for item in statement.value.keywords)]
                    supplied = [literals[arg.id] for arg in parameters if isinstance(arg, ast.Name) and arg.id in literals]
                    if supplied and not inputs:
                        inputs = supplied[:2]
                        receiver = statement.targets[0].id
                continue
            if not inputs or not isinstance(statement, ast.Expr) or not isinstance(statement.value, ast.Call):
                continue
            if index + 1 >= len(block):
                continue
            comment = block[index + 1][1].strip()
            if not comment.startswith("# ") or len(comment) > 200:
                continue
            try:
                result = ast.literal_eval(comment[2:])
                json.dumps(result, allow_nan=False)
            except (SyntaxError, TypeError, ValueError, RecursionError):
                continue
            call = statement.value
            if (isinstance(call.func, ast.Name) and call.func.id in {"print", "list", "tuple"}
                    and len(call.args) == 1 and isinstance(call.args[0], ast.Call)):
                call = call.args[0]
            name = dotted(call.func)
            if name and name.rsplit(".", 1)[0] == receiver:
                results.append({"line": line, "input": content.strip(), "output": result, "method": name.rsplit(".", 1)[-1]})
        if results:
            return {"inputs": inputs, "results": results[:4]}
    return None


LOOKUP_TERMS = re.compile(r"[a-z][a-z0-9]+|[\u3400-\u9fff]{2,}")
MECHANISM_TERMS = {
    "input-types": "dispatch types type 分派 类型",
    "managed": "context manager contextmanager cleanup resource 资源 清理",
    "exit": "context manager cleanup exit resource 资源 清理",
    "finally": "cleanup resource release finally 资源 清理",
    "with": "context manager cleanup resource 资源 清理",
    "async-with": "async context manager cleanup resource 资源 清理",
    "handler": "exception error recovery fallback 异常 错误",
    "yield": "generator iteration stream 迭代 生成器",
}


def matches_topic(topic, value):
    terms = set(LOOKUP_TERMS.findall(topic.casefold()))
    prepared = re.sub(r"([a-z])([A-Z])", r"\1 \2", value)
    words = set(LOOKUP_TERMS.findall(prepared.casefold()))
    return len(terms & words) + sum(
        word in topic and word not in terms for word in words if re.fullmatch(r"[\u3400-\u9fff]+", word)
    )


def site_score(topic, site):
    return 2 * matches_topic(topic, MECHANISM_TERMS[site["kind"]]) + matches_topic(topic, site["scope"])


class PythonObservations(ast.NodeVisitor):
    def __init__(self, structure):
        self.symbols = []
        self.sites = []
        self.scopes = []
        self.iterated = set()
        self.varargs = set()
        self.in_class = False
        self.decorators = set()
        for node in structure.body:
            if isinstance(node, ast.ImportFrom) and node.module == "contextlib":
                self.decorators.update(alias.asname or alias.name for alias in node.names
                                       if alias.name in {"contextmanager", "asynccontextmanager"})
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "contextlib":
                        self.decorators.update((alias.asname or alias.name) + "." + name
                                               for name in ("contextmanager", "asynccontextmanager"))

    def note(self, kind, node, **facts):
        site = {"kind": kind, "line": node.lineno, "scope": ".".join(self.scopes)}
        if isinstance(node, (ast.With, ast.AsyncWith)):
            expression = node.items[0].context_expr
            expression = expression.func if isinstance(expression, ast.Call) else expression
            site["subject"] = dotted(expression)
        self.sites.append(site | facts)

    def visit_definition(self, node):
        parent_is_class = self.in_class
        self.in_class = isinstance(node, ast.ClassDef)
        if len(self.scopes) < 2:
            self.symbols.append({"name": ".".join([*self.scopes, node.name]), "line": node.lineno})
        self.scopes.append(node.name)
        if parent_is_class and not self.in_class and node.name in {"__exit__", "__aexit__"}:
            self.note("exit", node, actions=visible_actions(node.body))
        if not self.in_class:
            for mark in node.decorator_list:
                if (name := dotted(mark)) in self.decorators:
                    self.note("managed", node, subject=name)
        previous_varargs = self.varargs
        if not self.in_class and node.args.vararg:
            self.varargs = previous_varargs | {node.args.vararg.arg}
        self.generic_visit(node)
        self.varargs = previous_varargs
        self.scopes.pop()
        self.in_class = parent_is_class

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = visit_definition

    def first_argument(self, node):
        return (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name)
                and node.value.id in self.varargs and isinstance(node.slice, ast.Constant)
                and node.slice.value == 0)

    def visit_Call(self, node):
        if isinstance(node.func, ast.Name) and node.func.id == "type" and len(node.args) == 1:
            argument = node.args[0]
            if isinstance(argument, ast.Name) and argument.id in self.iterated:
                self.note("input-types", node, actions=["逐个读取各位置参数的类型"])
            elif self.first_argument(argument):
                self.note("input-types", node, actions=["读取第一个位置参数的类型"])
        self.generic_visit(node)

    def visit_Attribute(self, node):
        if node.attr == "__class__" and self.first_argument(node.value):
            self.note("input-types", node, actions=["读取第一个位置参数的类型"])
        self.generic_visit(node)

    def visit_GeneratorExp(self, node):
        previous = self.iterated
        self.iterated = previous | {
            part.target.id for part in node.generators
            if isinstance(part.target, ast.Name) and isinstance(part.iter, ast.Name)
            and part.iter.id in self.varargs
        }
        self.generic_visit(node)
        self.iterated = previous

    visit_ListComp = visit_GeneratorExp

    def visit_Try(self, node):
        if node.finalbody:
            self.note("finally", node.finalbody[0], actions=visible_actions(node.finalbody))
        self.generic_visit(node)

    visit_TryStar = visit_Try

    def visit_ExceptHandler(self, node):
        choices = node.type.elts if isinstance(node.type, ast.Tuple) else [node.type]
        names = [dotted(item) for item in choices if dotted(item)]
        self.note("handler", node, catches=" / ".join(names) or
                  ("任意异常" if node.type is None else "由表达式指定的异常"),
                  actions=visible_actions(node.body))
        self.generic_visit(node)

    def visit_With(self, node):
        self.note("with", node)
        self.generic_visit(node)

    def visit_AsyncWith(self, node):
        self.note("async-with", node)
        self.generic_visit(node)

    def visit_Yield(self, node):
        self.note("yield", node)
        self.generic_visit(node)

    visit_YieldFrom = visit_Yield


def observe(item, topic):
    suffix = PurePosixPath(item.name).suffix.lower()
    observation = {
        "title": item.title, "locator": item.locator, "name": item.name, "project": item.project,
        "version": item.version, "origin": item.origin, "license": item.license,
        "lines": len(item.text.splitlines()), "symbols": [], "sites": [], "counts": {}, "leads": [],
        "method": "文本查阅" if suffix in DOCUMENTS else "源码文本查阅",
    }
    if suffix in {".py", ".pyi"}:
        try:
            structure = ast.parse(item.text)
            inspection = PythonObservations(structure)
            inspection.visit(structure)
            observation["method"] = "Python 语法树静态观察"
            observation["symbols"] = inspection.symbols[:16]
            observation["counts"] = dict(Counter(site["kind"] for site in inspection.sites))
            observation["sites"] = [
                max((site for site in inspection.sites if site["kind"] == kind),
                    key=lambda site: site_score(topic, site))
                for kind in MEANINGS if kind in observation["counts"]
            ]
        except (SyntaxError, RecursionError, ValueError) as error:
            observation["limit"] = f"语法树不可用（{type(error).__name__}）"
    if suffix in DOCUMENTS:
        observation["author_note"] = readme_excerpt(item.text, item.name)
        if observation["author_note"]:
            observation["examples"] = documented_examples(item.text)
            observation["fenced_example"] = fenced_examples(item.text)
        observation["headings"] = [
            {"line": number, "text": match[1][:90]}
            for number, line, language in fenced_lines(item.text)
            if language is None and (match := re.match(r"^#{1,4}\s+(.+)$", line))
        ][:4]
        authored_links = item.text + "\n" + "\n".join(item.document_links)
        for name in dict.fromkeys(SAFE_REPO.findall(authored_links)):
            if (name.casefold() != item.project.casefold()
                    and all(REPO_NAME.fullmatch(part) and part not in {".", ".."} for part in name.split("/"))):
                observation["leads"].append({"label": name, "url": "https://github.com/" + name,
                                             "relation": "材料中实际出现的仓库链接"})
        for doi in dict.fromkeys(DOI.findall(authored_links)):
            observation["leads"].append({"label": doi, "url": "https://doi.org/" + quote(doi, safe="/:"),
                                         "relation": "材料中实际出现的 DOI"})
    if PurePosixPath(item.name).name == "package.json":
        try:
            manifest = json.loads(item.text)
            for name, constraint in manifest.get("dependencies", {}).items():
                if re.fullmatch(r"(?:@[a-zA-Z0-9_.-]+/)?[a-zA-Z0-9_.-]+", name):
                    observation["leads"].append({"label": f"{name} {str(constraint)[:45]}",
                                                 "url": "https://www.npmjs.com/package/" + name,
                                                 "relation": "清单声明的运行依赖"})
        except (ValueError, AttributeError):
            observation["limit"] = "没有可读取的依赖清单"
    observation["leads"] = observation["leads"][:5]
    return observation


def plain(value):
    text = " ".join(str(value).split())
    return re.sub(r"([\\`*_\[\]{}!|])", r"\\\1", escape(text, quote=False))


def link(label, url):
    try:
        https_parts(url)
    except ValueError:
        return plain(label)
    encoded = quote(url, safe=":/?#[]@!$&'()*+,;=%")
    return f"[{plain(label)}](<{encoded}>)"


def case_source(label, ref):
    if ref.startswith("https://"):
        return link(label, ref)
    return f"{plain(label)}（本地原件 {plain(ref)}）"


def origin(row, line=None):
    ref = row["locator"]
    label = row["title"] + (f" 第 {line} 行" if line else "")
    if ref.startswith("https://"):
        if line and "github.com/" in ref and "/blob/" in ref:
            ref = ref.split("#")[0] + f"#L{line}"
        return link(label, ref)
    return plain(ref + (f" 第 {line} 行" if line else ""))


def describes_material(document, primary):
    if primary is None or document is primary:
        return True
    return bool(document["project"] and document["project"] == primary["project"]
                and document["version"] == primary["version"])


def render(result):
    topic, materials, references, cases = (result[key] for key in ("topic", "materials", "references", "cases"))
    ranked = [(site_score(topic, site), row, site) for row in materials for site in row["sites"]]
    confidence, observed, site = max(ranked, key=lambda entry: entry[0], default=(0, None, None))
    topic_unspecified = topic == "用户提供的材料"
    if not confidence and not topic_unspecified:
        observed = site = None
    primary = observed or next(iter(materials), None)
    case_focus = cases[0] if cases and primary is None else None
    author = next((row for row in materials if row.get("author_note") and describes_material(row, primary)), None)
    headline = [f"# 代码价值研究｜{plain(topic)}", "", "## 发现了什么", ""]
    structure = result.get("source_structure")
    if structure is not None:
        headline += [f"从本地 {plain(structure['language'])} 源码提取了 "
                     f"{plain(structure['symbol'])} 的调用与控制结构。", ""]
    examples = author.get("examples", []) if author else []
    if examples:
        sample = "，".join(f"输入 {plain(row['input'])}，文档给出 {plain(row['output'])}" for row in examples)
        headline += [f"**用例。** 同一个调用可以随输入产生不同结果。{sample}。"
                     f"这是作者给出的例子，本次未执行。 {origin(author, examples[0]['line'])}", ""]
    block = author.get("fenced_example") if author else None
    if block and not examples:
        documented = ", ".join(plain(value) for value in block["inputs"])
        outcomes = [item for item in block["results"] if item["method"] in RESULT_LABELS]
        outcomes = (outcomes or block["results"])[:2]
        descriptions = []
        for item in outcomes:
            label = RESULT_LABELS.get(item["method"], item["input"])
            output = item["output"]
            if item["method"] == "get_opcodes" and isinstance(output, list):
                changes = Counter(row[0] for row in output if isinstance(row, list) and row and isinstance(row[0], str))
                words = {"equal": "保留", "replace": "替换", "insert": "插入", "delete": "删除"}
                summary = "、".join(f"{count} 处{words[kind]}" for kind, count in changes.items() if kind in words)
            else:
                summary = ""
            descriptions.append(plain(summary) if summary else f"{plain(label)}为 {plain(str(output)[:120])}")
        headline += [f"**作者给出的具体用例。** 输入 {documented}。文档中{'，'.join(descriptions)}。"
                     f"本次未执行该例。 {origin(author, outcomes[0]['line'])}", ""]
    if observed:
        meaning, effect = MEANINGS[site["kind"]]
        example = observed_action(site)
        detail = f"在 {plain(site['scope'])} 中" if site["scope"] else "在该代码中"
        headline += [f"**找到一个可核查的做法。** {detail}看到了{meaning}。{example}{effect}。 "
                     f"{origin(observed, site['line'])}"]
    elif primary:
        headline += [f"**本次取得的材料。** {origin(primary)}。目前可初步查阅原件，"
                     "与本问题的实际关联和使用效果待验证。"]
    elif cases:
        headline += [f"找到相关案例 **{plain(cases[0]['title'])}**。可从已有证据和关联原件继续查阅。"]
    elif structure is not None:
        headline += ["源码结构已记录，尚无可供判断的对应案例。"]
    elif result["suggestions"]:
        headline += ["目前有可继续使用的检索方案，尚无可供判断的新材料。"]
    else:
        headline += ["本次未读到材料。提供本地文本或补充研究主题后可继续。"]
    selected = result["selected_candidate"]
    if selected and selected["via"] == "既有案例扩展":
        presence = selected["in_original_sample"]
        status = "原始查询返回的最多五项中也包含它。" if presence else "原始查询返回的最多五项中没有它。"
        if presence is None:
            status = "原始查询未取得结果，两次查询的区别尚无法确认。"
        headline += ["", f"沿既有案例带出的搜索词找到了 {plain(selected['name'])}。{status}"]
    if author:
        note = author["author_note"]
        headline += ["", f"**作者说明。** README 写道「{plain(note['text'])}」。这是理解用途的起点。 "
                     f"{origin(author, note['line'])}"]

    quality = ["", "## 有多好？", ""]
    shared = []
    if confidence and observed and references and site["kind"] == "input-types":
        comparison = next(((row, item) for row in references for item in row["sites"]
                           if item["kind"] == site["kind"] and site_score(topic, item)), None)
        if comparison:
            ref, ref_site = comparison
            shared = [site["kind"]]
            quality += ["**可以对照的选择范围。** 两份源码都读取输入的类型。可先看读取了哪些参数，再试相同的调用。", "",
                        f"- 待研究代码。{observed_action(site)} {origin(observed, site['line'])}",
                        f"- 既有参照。{observed_action(ref_site)} {origin(ref, ref_site['line'])}", "",
                        "**实际效果仍未知。** 这些位置还需实跑才能比较能处理的输入、结果和代价。"]
    if not quality[-1] and case_focus:
        quality += [f"**{plain(case_focus['title'])}的已有证据。** {plain(case_focus['evidence'])} "
                    f"{case_source(*case_focus['links'][0])}",
                    f"**适用条件。** {plain(case_focus['boundary'])} 本次报告未重跑。"]
    elif not quality[-1]:
        quality = []

    strengths = ["", "## 好在哪？", ""]
    if observed:
        relevant = [item for item in observed["sites"] if site_score(topic, item)] or [site]
        for item in sorted(relevant, key=lambda item: -site_score(topic, item))[:1]:
            label, purpose = MEANINGS[item["kind"]]
            scope = f"在 {plain(item['scope'])} 中，" if item["scope"] else ""
            strengths.append(f"- **代码中已观察。** {scope}{label}。{observed_action(item)}{purpose}。 "
                             f"{origin(observed, item['line'])}")
    elif case_focus:
        strengths += [f"**案例做法。** {plain(case_focus['action'])} {case_source(*case_focus['links'][0])}"]
    else:
        strengths = []
    if not observed and primary and primary.get("headings"):
        heading = primary["headings"][0]
        headline += ["", f"原件小节「{plain(heading['text'])}」。 {origin(primary, heading['line'])}"]

    reuse = ["", "## 好的价值可以复用吗？", ""]
    if cases and shared:
        reuse += [f"**候选试法。** {NEXT_CHECKS[shared[0]]}。"
                  "将同一试法用于两个位置，确认你需要的结果能够保留，再判断是否借用。"]
    elif observed:
        reuse += [f"**候选试法。** {NEXT_CHECKS[site['kind']]}。"
                  "这项观察提供了一个可试的入口，迁移效果仍待验证。"]
    elif block:
        reuse += ["**候选试法。** 先用你自己的两份材料替换示例里的输入，检查输出是不是你要的结果。"
                  "本次只取得了作者用例，迁移效果仍未知。"]
    elif case_focus:
        reuse += [f"**候选。** {plain(case_focus['possibility'])} "
                  "这是既有研究提供的试法，本次尚未验证它能迁移到新材料。"]
    else:
        reuse = []

    leads = [(row, lead) for row in materials for lead in row["leads"]]
    potential = ["", "## 还有哪些潜在价值？", ""]
    if leads:
        row, lead = leads[0]
        potential += [f"**值得继续查的关系。** {origin(row)} 提供了{plain(lead['relation'])}"
                      f" {link(lead['label'], lead['url'])}。可以核对对方解决了哪一段问题，"
                      "以及能否形成一个可比较的实现。关系本身只表明发现路径。"]
    elif observed:
        potential += ["**待验证的下一步。** 检查该机制是否只出现在这一个位置。"
                      "可沿下方的源码及同类实现入口，看其他调用者是否采用不同做法。"]
    elif primary is None and result.get("related_cases"):
        related = result["related_cases"][0]
        potential += [f"**{plain(related['kind'])}。** {plain(related['reason'])} "
                      f"{case_source(related['title'], related['origin'][1])}"]
    else:
        potential = []

    evidence = ["", "## 深入阅读", "", "### 证据和范围", ""]
    for index, row in enumerate(materials + references):
        counts = "、".join(f"{MEANINGS[kind][0]} {count} 处" for kind, count in row["counts"].items())
        license_note = f"；仓库标记的许可 {plain(row['license'])}" if row["license"] else ""
        scope = "本次材料" if index < len(materials) else "本次读到的既有源码参照"
        evidence.append(f"- **{scope}。** {origin(row)}。{plain(row['origin'])}，{plain(row['method'])}，"
                        f"{row['lines']} 行；版本 {plain(row['version'])}{license_note}。"
                        + (f" {counts}。" if counts else ""))
        for symbol in row["symbols"][:4]:
            evidence.append(f"  - 定义 {plain(symbol['name'])}。 {origin(row, symbol['line'])}")
        for heading in row.get("headings", [])[:3]:
            evidence.append(f"  - 原件小节标记「{plain(heading['text'])}」。 {origin(row, heading['line'])}")
        if row.get("limit"):
            evidence.append(f"  - {plain(row['limit'])}。")
    for row, lead in leads[:6]:
        evidence.append(f"- {origin(row)} · {plain(lead['relation'])} · {link(lead['label'], lead['url'])}")
    for issue in result["issues"]:
        evidence.append(f"- {plain(issue)}")
    evidence += ["- 本次只读取选中的文本与文件。报告引用的已有实测见各自原件，本次未执行源码及依赖。"]
    if structure is not None:
        evidence += [
            "", "### 本地源码结构", "",
            (f"- {plain(structure['file'])} · {plain(structure['symbol'])} · "
             f"第 {structure['first_line']}–{structure['last_line']} 行。"
             f" SHA-256：{plain(structure['source_sha256'])}。"),
            "- 调用名与控制节点来自语法树。检索用的机制词是启发式线索，实际可达性和行为需按原件复核。",
        ]
        if structure["file_has_parse_errors"]:
            evidence += ["- 文件其他位置含解析错误。所选定义内未见解析错误。"]
        if structure["sites_truncated"]:
            evidence += ["- 回执仅保留前 48 处调用与前 24 处控制节点。"]
        for site in sorted(structure["calls"] + structure["controls"], key=lambda row: row["line"]):
            evidence += [f"- 第 {site['line']} 行 · {plain(site.get('name', site.get('kind')))}"]
    if cases:
        evidence += ["", "### 已有案例及其历史证据", ""]
    for case in cases:
        match = result.get("case_matches", {}).get(case["id"], {})
        phrases = "、".join(plain(phrase) for phrase in match.get("phrases", ()))
        reason = match.get("via", "")
        if phrases:
            reason += f"「{phrases}」"
        evidence.append(f"- **{plain(case['title'])}**（{plain(case['id'])}，{plain(case['version'])}）"
                        f"{' · ' + reason if reason else ''}。"
                        f"{plain(case['evidence'])} 使用条件是 {plain(case['boundary'])} "
                        + " · ".join(case_source(*row) for row in case["links"]))
        if case is not case_focus:
            evidence.append(f"  - 该案例的复用线索。{plain(case['possibility'])}")
    if result.get("query_routes"):
        evidence += ["", "### 本地查询路径", ""]
        for route in result["query_routes"]:
            hits = []
            for hit in route["hits"]:
                fragments = "、".join(plain(word) for word in hit.get("fragments", ()))
                hits.append(plain(hit["id"]) + (f"（字符片段 {fragments}）" if fragments else ""))
            source = route.get("source")
            provenance = f" · {plain(source)}" if source else ""
            evidence.append(f"- 「{plain(route['query'])}」{provenance} · 权重 {route['weight']} · "
                            + (" → ".join(hits) if hits else "无案例"))
    if result.get("related_cases"):
        evidence += ["", "### 近邻、演化与反例", ""]
        for row in result["related_cases"]:
            evidence.append(f"- **{plain(row['kind'])}** · {plain(row['from'])} → {plain(row['target'])}。"
                            f"{plain(row['reason'])} {plain(row['version'])}。{plain(row['boundary'])} "
                            f"{case_source(row['title'], row['origin'][1])} · "
                            f"{case_source('关系依据', row['ref'])}")
    evidence += ["", "### 检索建议", ""]
    for row in result["suggestions"]:
        evidence.append(f"- **{plain(row['platform'])}**。{plain(row['purpose'])}"
                        f" {link('打开搜索', row['url'])}")
        evidence.extend([f"  - 可复制：`{row['query']}`", f"  - 来源：{plain(row['source'])}"])
    if result["searches"]:
        evidence += ["", "### 在线候选与复现路径", ""]
        for search in result["searches"]:
            provenance = f" · {plain(search['source'])}" if search.get("source") else ""
            evidence.append(f"- {link(search['kind'] + ' ' + search['query'], search['url'])}"
                            + provenance + (" · 平台注明结果可能不全。" if search.get("incomplete") else "。"))
            for item in search["results"]:
                text = plain(item["description"])
                evidence.append(f"  - {link(item['name'], item['url'])}"
                                + (f" · 仓库自述「{text}」" if text else ""))
    return "\n".join(headline + quality + strengths + reuse + potential + evidence) + "\n"

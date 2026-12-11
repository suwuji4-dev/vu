"""Turn a topic, a VU case, or supplied materials into a Markdown research report."""

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys
from urllib.parse import urlencode, urlsplit

from research_materials import PublicReader, github_proxy_address, github_target, read_material, read_repository, search_github
from research_library import bundled_cases, case_index, load_cases, related_cases
from research_queries import fuse_routes, partial_matches
from research_value import IDENTIFIER, MEANINGS, observe, plain, render


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "engine"))
from engine import run as compare_evidence


NETWORK_ERRORS = (OSError, ValueError, KeyError, TimeoutError)
WORDS = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]*|[\u3400-\u9fff]+")
GENERIC = {"cpython", "python", "sqlite", "github", "git", "src", "blob", "www", "docs", "lib"}
CASE_STOP_WORDS = GENERIC | {"and", "the", "are", "for", "from", "how", "with", "into",
                            "what", "code", "of", "to", "in", "on", "or", "by", "is", "be"}


def terms_of(topic):
    terms = [topic] if topic else []
    for word in WORDS.findall(topic):
        if re.fullmatch(r"[\u3400-\u9fff]+", word) and len(word) > 3:
            terms.extend(word[index:index + 2] for index in range(len(word) - 1))
        elif len(word) > 1:
            terms.append(word)
    return list(dict.fromkeys(terms))[:28]


def source_matches(case, topic):
    query = topic.casefold().strip().rstrip("/")
    identifiers = {case["id"].casefold(), case["title"].casefold(),
                   case["title"].split("·", 1)[0].strip().casefold(), case["version"].casefold()}
    version_pattern = r"(?<![\w.])v?\d+\.\d+(?:\.\d+)?(?![\w.])"
    identifiers.update(re.findall(version_pattern, case["version"].casefold()))
    for _, url in case["links"]:
        identifiers.add(url.casefold().rstrip("/"))
        parsed = urlsplit(url.casefold())
        parts = parsed.path.strip("/").split("/")
        if parsed.hostname == "github.com" and len(parts) >= 2:
            repository = parts[1].removesuffix(".git")
            identifiers.update({repository, parts[0] + "/" + repository})
            if len(parts) >= 4 and parts[2] in {"blob", "tree", "commit"}:
                ref = parts[3]
                if re.fullmatch(version_pattern, ref.removeprefix("version-")) or re.fullmatch(r"[a-f0-9]{7,40}", ref):
                    identifiers.add(ref)
                    identifiers.add(parts[0] + "/" + repository + "@" + ref)
    return query in identifiers


def capability_terms(text):
    return {word.casefold() for word in WORDS.findall(text) if word.casefold() not in CASE_STOP_WORDS}


def capability_aliases(case, topic):
    query = topic.casefold().strip()
    authored = []
    for item in case.get("research_terms", []):
        authored.append(item["term"].casefold())
        authored.extend(alias.strip().casefold() for alias in re.split(r"[、,，;；]", item["use"]))
    return list(dict.fromkeys(alias for alias in authored if alias and (
        alias == query or
        ((len(capability_terms(alias)) > 1 or re.fullmatch(r"[\u3400-\u9fff]{2,}", alias))
         and re.search(r"(?<![a-z0-9_])" + re.escape(alias) + r"(?![a-z0-9_])", query)))))


def capability_overlap(case, topic, terms):
    if capability_aliases(case, topic):
        return True
    description = " ".join(case[key] for key in ("title", "kind", "action", "evidence", "boundary", "possibility"))
    description += " " + " ".join(item["use"] + " " + item["term"] for item in case.get("research_terms", []))
    if len(capability_terms(topic) & capability_terms(description)) >= 2:
        return True
    # A single incidental Chinese bigram is too weak unless explicitly authored as a use.
    return any(re.fullmatch(r"[\u3400-\u9fff]{3,}", term) and term in description for term in terms)


def pick_cases(catalog, requested, topic, notes):
    by_id = {case["id"]: case for case in catalog}
    selected = [by_id[name] for name in dict.fromkeys(requested)]
    explicit = [case for case in catalog if case not in selected and source_matches(case, topic)]
    if explicit:
        notes.append("部分案例按明确项目、地址或版本定位，可阅读原件后判断用途")
        return (selected + explicit)[:3]
    terms = [term for term in terms_of(topic) if term.casefold() not in CASE_STOP_WORDS]
    if not terms:
        return selected
    candidates = [case for case in catalog if case not in selected and capability_overlap(case, topic, terms)]
    if not candidates:
        return selected
    data = {
        "sources": {case["id"]: {"title": case["title"], "ref": case["links"][0][1]} for case in candidates},
        "objects": [
            {"id": case["id"], "title": case["title"], "kind": case["kind"], "source": case["id"],
             "text": "\n".join([case["id"], case["kind"], case["action"], case["evidence"],
                                case["boundary"], case["possibility"],
                                *[item["use"] + " " + item["term"] for item in case.get("research_terms", [])]])}
            for case in candidates
        ],
        "evidence": [],
    }
    authored = {case["id"]: max(map(len, capability_aliases(case, topic)), default=0) for case in candidates}
    try:
        matches = compare_evidence(data, {"narrative": "从真实案例找同题能力",
                                         "search": {"terms": terms}})["search"]["hits"]
    except sqlite3.Error:
        notes.append("本机 SQLite 全文检索不可用，保留已录入词组命中的案例")
        matches = []
    ranked = list(dict.fromkeys([match["id"] for match in matches] + [key for key in authored if authored[key]]))
    ranked.sort(key=lambda key: -authored[key])
    return (selected + [by_id[key] for key in ranked])[:3]


def discover_queries(topic, cases):
    seed = " ".join(WORDS.findall(topic))[:120].strip()
    if not seed and cases:
        seed = cases[0]["title"].split("·")[0].strip()
    suggestions, searches = [], []
    if seed:
        searches.append(("原始意愿", f"{seed} in:name,description,readme"))
        suggestions.append({
            "platform": "通用网页搜索", "query": seed,
            "url": "https://www.google.com/search?" + urlencode({"q": seed}),
            "purpose": "先了解原始问题有哪些实现及术语。",
            "source": "本次提交的公开检索意愿或选定的 VU 案例",
        })
    existing = {token.casefold() for token in WORDS.findall(seed)}
    for case in cases:
        title_terms = IDENTIFIER.findall(case["title"])
        research_terms = sorted(case.get("research_terms", []), key=lambda item: -sum(
            word in item["use"].casefold() for word in existing if len(word) >= 2))
        choices = [word for word in dict.fromkeys([row["term"] for row in research_terms] + title_terms)
                   if word.casefold() not in GENERIC | existing and not word.isdigit()]
        if not choices:
            continue
        marker = choices[0]
        source = next((row["ref"] for row in research_terms if row["term"] == marker), case["links"][0][1])
        existing.add(marker.casefold())
        specific = f'"{marker}" in:readme'
        if "python" in {token.casefold() for token in WORDS.findall(seed)}:
            specific += " language:Python"
        searches.append(("既有案例扩展", specific))
        suggestions.append({
            "platform": "GitHub 仓库搜索", "query": specific,
            "url": "https://github.com/search?" + urlencode({"q": specific, "type": "repositories"}),
            "purpose": f"沿 {marker} 找使用者、同类实现或可对照的实例。",
            "source": case["title"] + " · " + source,
        })
        suggestions.append({
            "platform": "学术检索", "query": f"{seed} {marker}".strip(),
            "url": "https://scholar.google.com/scholar?" + urlencode({"q": f"{seed} {marker}".strip()}),
            "purpose": "查找方法、原始实验和必要前提。",
            "source": case["title"] + " · " + source,
        })
    if not any(item["platform"] == "GitHub 仓库搜索" for item in suggestions) and searches:
        query = searches[0][1]
        suggestions.append({
            "platform": "GitHub 仓库搜索", "query": query,
            "url": "https://github.com/search?" + urlencode({"q": query, "type": "repositories"}),
            "purpose": "查找可取得的代码仓库及原始说明。",
            "source": "本次提交的公开检索意愿或选定的 VU 案例",
        })
    return suggestions, searches[:2]


def online_results(reader, planned, notes):
    searches = []
    for label, query in planned:
        try:
            source = "程序依据公开案例扩展" if label == "既有案例扩展" else "原始意愿"
            searches.append({"kind": label, "source": source, **search_github(reader, query)})
        except NETWORK_ERRORS as error:
            notes.append(f"GitHub {label}查询未完成（{error}）；仍可使用辅助检索和本地材料")
    return searches


def follow_candidate(reader, searches, topics, notes):
    original = next((search for search in searches if search["kind"] == "原始意愿"), None)
    baseline = {item["name"] for item in original["results"]} if original is not None else set()
    checked = set()
    expanded = next((search for search in searches if search["kind"] == "既有案例扩展"), None)
    novel_first = sorted(expanded["results"], key=lambda item: item["name"] in baseline) if expanded else []
    queues = [(expanded, novel_first[:1]), (original, original["results"] if original else []),
              (expanded, novel_first[1:])]
    for search, queue in queues:
        for item in queue:
            if item["name"] in checked:
                continue
            if len(checked) >= 2:
                return [], None
            checked.add(item["name"])
            try:
                items, issues = read_repository(reader, github_target(item["url"]), topics)
                notes.extend(issues)
            except NETWORK_ERRORS as error:
                notes.append(f"{item['name']}: 候选源码读取失败（{error}）")
                continue
            if items and search is expanded:
                marker = search["query"].partition('"')[2].partition('"')[0]
                literal = re.compile(r"(?<!\w)" + re.escape(marker) + r"(?!\w)", re.IGNORECASE)
                documents = [material.text for material in items
                             if material.name.rsplit("/", 1)[-1].casefold().startswith("readme")]
                if not marker or not any(literal.search(body) for body in [item["name"], item["description"], *documents]):
                    notes.append(f"{item['name']}：候选原件未印证扩展词「{marker}」，保留在在线候选中")
                    continue
            if items:
                return items, {"name": item["name"], "via": search["kind"],
                               "query": search["query"],
                               "in_original_sample": item["name"] in baseline if original is not None else None}
    return [], None


def material_suggestions(observations):
    suggestions = []
    keywords = {
        "input-types": "Python type-based dispatch examples",
        "managed": "Python contextlib contextmanager cleanup",
        "exit": "Python context manager __exit__", "finally": "Python try finally cleanup",
        "with": "Python context manager usage", "async-with": "Python async context manager",
        "handler": "Python exception handling design", "yield": "Python generator iteration",
    }
    first = next((row for row in observations if row["sites"]), None)
    if first:
        site = first["sites"][0]
        query = keywords[site["kind"]]
        suggestions.append({
            "platform": "通用网页搜索", "query": query,
            "url": "https://www.google.com/search?" + urlencode({"q": query}),
            "purpose": f"查找「{MEANINGS[site['kind']][0]}」的实际用例和前提。",
            "source": f"本次读取的 {first['title']} 第 {site['line']} 行。只使用公开的语言机制词",
        })
    return suggestions


def research(topic, materials, requested, search, offline, library=None, variants=(), model_variants=(),
             github_proxy=None, structure=None):
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    public = bundled_cases()
    local = load_cases(library, local=True) if library is not None else []
    catalog = public + local
    by_id = case_index(catalog)
    notes = []
    tastes = terms_of(topic)
    locator = materials[0] if not topic and materials and materials[0].startswith("https://") else ""
    original = topic or locator
    base_cases = pick_cases(catalog, requested, original, notes)
    public_cases = [case for case in base_cases if case in public]
    fixed = {case["id"] for case in base_cases
             if case["id"] in requested or source_matches(case, original)}
    routes = []
    variants_with_source = [("用户改写", value) for value in variants]
    variants_with_source += [("模型改写", value) for value in model_variants]
    if structure:
        seen = {query for _, query in variants_with_source} | {original}
        variants_with_source += [("源码结构线索", query) for query in structure["queries"] if query not in seen]
    if variants_with_source:
        pending = [case for case in catalog if case["id"] not in fixed]
        hits = [{"id": case["id"]} for case in base_cases if case["id"] not in fixed]
        if original:
            routes.append({"query": original, "source": "原始意愿", "weight": 2,
                           "hits": hits or partial_matches(pending, original)})
        for source, variant in variants_with_source:
            hits = [{"id": case["id"]} for case in pick_cases(pending, (), variant, notes)]
            routes.append({"query": variant, "source": source, "weight": 1,
                           "hits": hits or partial_matches(pending, variant)})
    if not base_cases and not variants_with_source:
        hits = partial_matches(catalog, topic)
        if hits:
            routes.append({"query": topic, "source": "原始意愿", "weight": 1, "hits": hits})
    cases = base_cases
    if routes:
        order = [case["id"] for case in base_cases if case["id"] in fixed] + fuse_routes(routes)
        cases = [by_id[case_id] for case_id in order[:3]]
    suggestions, planned = discover_queries(topic, public_cases)
    reader = None if offline else PublicReader(github_proxy)
    if reader and github_proxy:
        notes.append("GitHub API 使用显式配置的 HTTP CONNECT 代理")
    documents, refs = [], []
    for ref in materials:
        try:
            loaded, issues = read_material(reader, ref, tastes)
            documents.extend(loaded)
            notes.extend(issues)
        except NETWORK_ERRORS as error:
            notes.append(f"{ref}: 未能读取材料（{error}）")

    searches = online_results(reader, planned, notes) if search == "github" and reader else []
    if search == "github" and planned and reader and not searches:
        notes.append("可通过 Git、浏览器或 GitHub 连接器取得原件，再使用 --offline --material 研究本地文本")
    selected = None
    if searches and not materials:
        documents, selected = follow_candidate(reader, searches, tastes, notes)
        if selected:
            notes.append(f"{selected['name']} 为查询候选；按检索来源和读取可用性选择，尚无优秀程度排名")

    if search == "github" and reader and documents and public_cases:
        for _, url in public_cases[0]["links"]:
            if "/blob/" not in url or github_target(url) is None:
                continue
            try:
                refs, issues = read_repository(reader, github_target(url), tastes)
                notes.extend(issues)
            except NETWORK_ERRORS as error:
                notes.append(f"既有源码参照本次未取得（{error}）")
            break
    if offline:
        notes.append("本次禁用所有网络请求，检索建议供人工使用")
    elif search == "none":
        notes.append("本次未启用外部搜索；仅按显式材料请求读取链接")
    observations = [observe(item, topic) for item in documents]
    result = {
        "topic": topic or (cases[0]["title"] if cases else "用户提供的材料"),
        "started_utc": started,
        "search_mode": "offline" if offline else search,
        "materials": observations,
        "references": [observe(item, topic) for item in refs],
        "cases": cases, "suggestions": suggestions + material_suggestions(observations),
        "case_matches": {
            case["id"]: {"via": "指定案例" if case["id"] in requested else
                         "原件定位" if source_matches(case, topic or locator) else
                         "能力短语" if capability_aliases(case, topic) else
                         "查询路径" if routes else "描述匹配",
                         "phrases": capability_aliases(case, topic)}
            for case in cases
        },
        "related_cases": related_cases(cases, by_id),
        "query_routes": routes,
        "searches": searches, "selected_candidate": selected,
        "issues": notes,
    }
    if structure is not None:
        result["source_structure"] = structure
    return result


def write_report(report, output):
    if output:
        with output.open("x", encoding="utf-8", newline="\n") as file:
            file.write(report)
    else:
        sys.stdout.reconfigure(encoding="utf-8")
        print(report, end="")


def revisit(argv):
    parser = argparse.ArgumentParser(prog="research.py revisit", description="从保存的研究回执生成可回查的报告。")
    parser.add_argument("evidence", type=Path, help="原 research 命令保存的 JSON 证据")
    parser.add_argument("--output", type=Path, help="写入新的 Markdown 文件")
    args = parser.parse_args(argv)
    try:
        original = args.evidence.read_bytes()
        result = json.loads(original.decode("utf-8-sig"))
        title, rest = render(result).split("\n", 1)
        note = (f"> 回查原始研究回执 {plain(args.evidence.name)}"
                f"（{plain(result.get('started_utc', '时间未记录'))}）。本次仅按回执重新生成报告。\n"
                f"> 原始回执 SHA-256：`{hashlib.sha256(original).hexdigest()}`")
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
        parser.error(f"无法回查研究回执：{error}")
    try:
        write_report(f"{title}\n\n{note}\n{rest}", args.output)
    except OSError as error:
        parser.exit(1, f"未能写入输出：{error}\n")


def main():
    if sys.argv[1:2] == ["visual"]:
        from research_visual import main as visual_command

        return visual_command(sys.argv[2:])
    if sys.argv[1:2] == ["revisit"]:
        return revisit(sys.argv[2:])
    if sys.argv[1:2] == ["compare"]:
        from research_compare import main as compare_command

        return compare_command(sys.argv[2:])
    parser = argparse.ArgumentParser(description="用主题、已有案例或材料生成 VU 的初步研究报告。")
    parser.add_argument("topic", nargs="?", default="", help="研究意愿，亦可直接提交一个 HTTPS 链接")
    parser.add_argument("--asset", action="append", default=[], metavar="ID", help="已有 VU 案例 ID，可重复")
    parser.add_argument("--library", type=Path, help="同时查阅指定的本地 JSON 案例库")
    parser.add_argument("--variant", action="append", default=[], metavar="QUERY",
                        help="用户提供的本地查询改写")
    parser.add_argument("--model-variant", action="append", default=[], metavar="QUERY",
                        help="模型提供的本地查询改写，与 --variant 合计最多两条")
    parser.add_argument("--material", action="append", default=[], metavar="PATH_OR_URL",
                        help="本地文件、目录或公开 HTTPS 链接，可重复")
    parser.add_argument("--source", type=Path, help="离线提取本地 Java、GDScript、JavaScript 或 TypeScript 的源码结构")
    parser.add_argument("--symbol", help="与 --source 配合使用的唯一函数或方法名")
    parser.add_argument("--search", choices=["none", "github"], default="none",
                        help="可选在线搜索，GitHub 使用公开接口")
    parser.add_argument("--github-proxy", metavar="HTTP_PROXY",
                        help="仅 GitHub API 使用指定的可信 HTTP CONNECT 代理")
    parser.add_argument("--offline", action="store_true", help="关闭所有网络读取")
    parser.add_argument("--output", type=Path, help="写入新的 Markdown 文件")
    parser.add_argument("--evidence", type=Path, help="写入新的 JSON 证据文件")
    args = parser.parse_args()
    args.topic = " ".join(args.topic.split())
    supplied = args.variant + args.model_variant
    if len(supplied) > 2 or any(not value.strip() or len(value) > 160 for value in supplied):
        parser.error("查询改写最多两条，每条 1 至 160 字")
    if args.topic.startswith(("https://", "http://")) and len(args.topic.split()) == 1:
        args.material.insert(0, args.topic)
        args.topic = ""
    if bool(args.source) != bool(args.symbol):
        parser.error("--source 与 --symbol 必须同时提供")
    if args.source and (args.search != "none" or args.github_proxy is not None):
        parser.error("本地源码结构入口仅支持离线研究")
    if not (args.topic or args.material or args.asset or args.source):
        parser.error("请提供研究主题、--asset、--material 或 --source")
    seen_queries = {args.topic.casefold()}
    variants, model_variants = [], []
    for target, values in ((variants, args.variant), (model_variants, args.model_variant)):
        for value in values:
            query = " ".join(value.split())
            if query.casefold() not in seen_queries:
                seen_queries.add(query.casefold())
                target.append(query)
    if len(args.topic) > 160 or len(args.material) > 4 or len(args.asset) > 3:
        parser.error("本次最多接收 160 字研究意愿、4 份材料和 3 件已有案例")
    if args.output and args.evidence and args.output.resolve() == args.evidence.resolve():
        parser.error("报告与证据需要使用不同路径")
    if args.github_proxy is not None:
        try:
            github_proxy_address(args.github_proxy)
        except ValueError as error:
            parser.error(str(error))
    for path in (args.output, args.evidence):
        if path and path.exists():
            parser.error(f"输出文件已存在：{path}")
    structure = None
    if args.source:
        from research_structure import inspect_source

        args.offline = True
        try:
            structure = inspect_source(args.source, args.symbol)
        except (OSError, ValueError) as error:
            parser.error(f"无法读取源码结构：{error}")
    try:
        result = research(args.topic, args.material, args.asset, args.search, args.offline, args.library,
                          variants, model_variants, args.github_proxy, structure)
    except KeyError as error:
        parser.error(f"无法定位已有案例：{error}")
    except (OSError, ValueError) as error:
        parser.error(f"无法读取案例库：{error}")
    report = render(result)
    try:
        write_report(report, args.output)
        if args.evidence:
            with args.evidence.open("x", encoding="utf-8", newline="\n") as file:
                json.dump(result, file, indent=2, ensure_ascii=False)
                file.write("\n")
    except OSError as error:
        parser.exit(1, f"未能写入输出：{error}\n")


if __name__ == "__main__":
    main()

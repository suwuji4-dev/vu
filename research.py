"""Turn a topic, a VU case, or supplied materials into a Markdown research report."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import sys
from urllib.parse import urlencode

from research_materials import PublicReader, github_target, read_material, read_repository, search_github
from research_value import IDENTIFIER, MEANINGS, observe, render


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


def pick_cases(catalog, requested, topic, notes):
    by_id = {case["id"]: case for case in catalog}
    selected = [by_id[name] for name in dict.fromkeys(requested)]
    terms = [term for term in terms_of(topic) if term.casefold() not in CASE_STOP_WORDS]
    if not terms:
        return selected
    data = {
        "sources": {case["id"]: {"title": case["title"], "ref": case["links"][0][1]} for case in catalog},
        "objects": [
            {"id": case["id"], "title": case["title"], "kind": case["kind"], "source": case["id"],
             "text": "\n".join([case["id"], case["version"], case["action"], case["evidence"],
                                case["boundary"], case["possibility"],
                                *[item["use"] + " " + item["term"] for item in case.get("research_terms", [])],
                                *[url for _, url in case["links"]]])}
            for case in catalog
        ],
        "evidence": [],
    }
    try:
        matches = compare_evidence(data, {"narrative": "从真实案例寻找检索参照",
                                         "search": {"terms": terms, "limit": 3}})["search"]["hits"]
    except sqlite3.Error:
        notes.append("本机 SQLite 缺少 FTS5 trigram，仍可指定已有案例及本地材料")
        return selected
    for match in matches:
        case = by_id[match["id"]]
        if case not in selected:
            selected.append(case)
    return selected[:3]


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
        source_terms = [
            word for _, url in case["links"]
            for segment in [url.rsplit("/", 1)[-1].split("#")[0].split(".")[0]]
            if not re.fullmatch(r"[0-9a-fA-F]{7,}|v[0-9]+", segment)
            for word in IDENTIFIER.findall(segment)
        ]
        choices = [word for word in dict.fromkeys([row["term"] for row in research_terms] + title_terms + source_terms)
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
            searches.append({"kind": label, **search_github(reader, query)})
        except NETWORK_ERRORS as error:
            notes.append(f"GitHub {label}查询未完成（{error}）；仍可使用辅助检索和本地材料")
    return searches


def follow_candidate(reader, searches, topics, notes):
    original = next((search for search in searches if search["kind"] == "原始意愿"), None)
    baseline = {item["name"] for item in original["results"]} if original is not None else set()
    checked = set()
    for search in reversed(searches):
        novel_first = sorted(search["results"], key=lambda item: item["name"] in baseline)
        for item in novel_first:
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


def research(topic, materials, requested, search, offline):
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with (ROOT / "web/catalog.json").open(encoding="utf-8") as catalog_file:
        catalog = json.load(catalog_file)
    notes = []
    tastes = terms_of(topic)
    cases = pick_cases(catalog, requested, topic, notes)
    suggestions, planned = discover_queries(topic, cases)
    reader = None if offline else PublicReader()
    documents, refs = [], []
    for ref in materials:
        try:
            loaded, issues = read_material(reader, ref, tastes)
            documents.extend(loaded)
            notes.extend(issues)
        except NETWORK_ERRORS as error:
            notes.append(f"{ref}: 未能读取材料（{error}）")

    searches = online_results(reader, planned, notes) if search == "github" and reader else []
    selected = None
    if searches and not materials:
        documents, selected = follow_candidate(reader, searches, tastes, notes)
        if selected:
            notes.append(f"{selected['name']} 为查询候选；按检索来源和读取可用性选择，尚无优秀程度排名")

    if search == "github" and reader and documents and cases:
        for _, url in cases[0]["links"]:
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
    return {
        "topic": topic or (cases[0]["title"] if cases else "用户提供的材料"),
        "started_utc": started,
        "search_mode": "offline" if offline else search,
        "materials": observations,
        "references": [observe(item, topic) for item in refs],
        "cases": cases, "suggestions": suggestions + material_suggestions(observations),
        "searches": searches, "selected_candidate": selected,
        "issues": notes,
    }


def main():
    if sys.argv[1:2] == ["compare"]:
        from research_compare import main as compare_command

        return compare_command(sys.argv[2:])
    parser = argparse.ArgumentParser(description="用主题、已有案例或材料生成 VU 的初步研究报告。")
    parser.add_argument("topic", nargs="?", default="", help="研究意愿，亦可直接提交一个 HTTPS 链接")
    parser.add_argument("--asset", action="append", default=[], metavar="ID", help="已有 VU 案例 ID，可重复")
    parser.add_argument("--material", action="append", default=[], metavar="PATH_OR_URL",
                        help="本地文件、目录或公开 HTTPS 链接，可重复")
    parser.add_argument("--search", choices=["none", "github"], default="none",
                        help="可选在线搜索，GitHub 使用公开接口")
    parser.add_argument("--offline", action="store_true", help="关闭所有网络读取")
    parser.add_argument("--output", type=Path, help="写入新的 Markdown 文件")
    parser.add_argument("--evidence", type=Path, help="写入新的 JSON 证据文件")
    args = parser.parse_args()
    args.topic = " ".join(args.topic.split())
    if args.topic.startswith(("https://", "http://")) and len(args.topic.split()) == 1:
        args.material.insert(0, args.topic)
        args.topic = ""
    if not (args.topic or args.material or args.asset):
        parser.error("请提供研究主题、--asset 或 --material")
    if len(args.topic) > 160 or len(args.material) > 4 or len(args.asset) > 3:
        parser.error("本次最多接收 160 字研究意愿、4 份材料和 3 件已有案例")
    if args.output and args.evidence and args.output.resolve() == args.evidence.resolve():
        parser.error("报告与证据需要使用不同路径")
    for path in (args.output, args.evidence):
        if path and path.exists():
            parser.error(f"输出文件已存在：{path}")
    try:
        result = research(args.topic, args.material, args.asset, args.search, args.offline)
    except KeyError as error:
        parser.error(f"无法定位已有案例：{error}")
    report = render(result)
    try:
        if args.output:
            with args.output.open("x", encoding="utf-8", newline="\n") as file:
                file.write(report)
        else:
            sys.stdout.reconfigure(encoding="utf-8")
            print(report, end="")
        if args.evidence:
            with args.evidence.open("x", encoding="utf-8", newline="\n") as file:
                json.dump(result, file, indent=2, ensure_ascii=False)
                file.write("\n")
    except OSError as error:
        parser.exit(1, f"未能写入输出：{error}\n")


if __name__ == "__main__":
    main()

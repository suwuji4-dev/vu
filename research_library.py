"""Read research case records and follow source-backed relations."""

import json
from pathlib import Path


CASE_FIELDS = ("id", "title", "kind", "version", "action", "evidence", "boundary", "possibility")


def bundled_cases():
    root = Path(__file__).resolve().parent
    return load_cases(root / "web/catalog.json") + load_cases(root / "research-library.json")


def load_cases(path, *, local=False):
    path = path.resolve()
    with path.open(encoding="utf-8") as source:
        cases = json.load(source)
    if not isinstance(cases, list):
        raise ValueError(f"{path}：案例库必须是 JSON 数组")
    for case in cases:
        if not isinstance(case, dict) or not all(case.get(key) and isinstance(case[key], str) for key in CASE_FIELDS):
            raise ValueError(f"{path}：案例必须提供 {', '.join(CASE_FIELDS)}")
        links = case.get("links")
        if (not isinstance(links, list) or not links or
                any(not isinstance(row, list) or len(row) != 2
                    or not all(isinstance(value, str) and value for value in row) for row in links)):
            raise ValueError(f"{path}：{case['id']} 需要至少一个有效来源")
        for field, keys in (("research_terms", ("term", "use", "ref")),
                            ("relations", ("target", "kind", "reason", "ref"))):
            rows = case.get(field, [])
            if (not isinstance(rows, list) or
                    any(not isinstance(row, dict) or
                        not all(row.get(key) and isinstance(row[key], str) for key in keys) for row in rows)):
                raise ValueError(f"{path}：{case['id']} 的 {field} 字段无效")
        if local:
            case["links"] = [[label, resolve_reference(path, ref)] for label, ref in links]
            for relation in case.get("relations", []):
                relation["ref"] = resolve_reference(path, relation["ref"])
    return cases


def resolve_reference(library, ref):
    if ref.startswith("https://"):
        return ref
    return (library.parent / Path(ref)).resolve().as_posix()


def case_index(catalog):
    by_id = {}
    for case in catalog:
        if case["id"] in by_id:
            raise ValueError(f"案例 ID 重复：{case['id']}")
        by_id[case["id"]] = case
    for case in catalog:
        for relation in case.get("relations", []):
            if relation["target"] not in by_id:
                raise ValueError(f"{case['id']}：找不到关系目标 {relation['target']}")
    return by_id


def related_cases(selected, by_id, limit=4):
    selected_ids = {case["id"] for case in selected}
    outgoing = [(case["id"], relation, "out") for case in selected for relation in case.get("relations", [])]
    incoming = [(case["id"], relation, "in") for case in by_id.values() if case["id"] not in selected_ids
                for relation in case.get("relations", []) if relation["target"] in selected_ids]
    seen = set()
    surfaced = set()
    related = []
    for source, relation, direction in outgoing + incoming:
        target = relation["target"]
        pair = (source, target, relation["kind"])
        if pair in seen or (direction == "in" and source in surfaced):
            continue
        seen.add(pair)
        other = by_id[target if direction == "out" else source]
        surfaced.add(other["id"])
        related.append({
            **relation, "from": source, "direction": direction, "title": other["title"],
            "version": other["version"], "origin": other["links"][0], "boundary": other["boundary"],
        })
        if len(related) == limit:
            break
    return related
